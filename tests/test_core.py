"""Tests for the core service layer and the resolver fixes behind it.

These pin the behaviour that the text commands, the scheduler, and the
on-demand path now share: polygon zones, home-aware disambiguation,
"nearest station that reports", "nearest forecast point by distance", and
text/binary renderings that come from the same object.
"""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from meshcore_weather.geodata import resolver
from meshcore_weather.parser.weather import WeatherStore
from meshcore_weather.core import render_text, services

AUSTIN = (30.27, -97.74)
FIXTURES = Path(__file__).parent / "fixtures"


def fresh(filename: str) -> str:
    """Re-stamp a fixture's KWIN receipt time to now: the store drops products
    older than 12 h, and the fixtures are real files from a fixed date."""
    import re
    return re.sub(r"_C_KWIN_\d{14}", f"_C_KWIN_{datetime.now(timezone.utc):%Y%m%d%H%M%S}", filename)


@pytest.fixture(autouse=True)
def _home():
    resolver.load()
    resolver.set_home(*AUSTIN)
    yield
    resolver._home = None


# -- Resolver -----------------------------------------------------------------


class TestResolver:
    def test_zone_by_polygon_not_centroid(self):
        # Cedar Park is in Williamson County (TXZ173); the nearest zone
        # centroid is Travis (TXZ192). Only polygon containment gets it right.
        r = resolver.resolve("Cedar Park TX")
        assert r["zones"][0] == "TXZ173"
        assert r["zone_method"] == "polygon"

    def test_bare_name_prefers_local_candidate(self):
        r = resolver.resolve("round rock")
        assert r["name"] == "Round Rock, TX"
        assert r["ambiguous"] == []

    def test_duplicate_name_in_state_prefers_local(self):
        # places.json has two "Lago Vista, TX": a colonia on the Rio Grande
        # and the Travis County city. Home is Austin, so the city wins.
        r = resolver.resolve("Lago Vista TX")
        assert abs(r["lat"] - 30.45) < 0.05

    def test_far_ambiguous_name_is_flagged(self):
        r = resolver.resolve("springfield")
        assert r["ambiguous"], "a far-away ambiguous bare name must be flagged"
        assert "add state" in render_text.place_label(r)

    def test_stations_ranked_with_distance(self):
        r = resolver.resolve("Round Rock, TX")
        # Georgetown (KGTU) and Austin Executive (KEDC) are both ~15-20 km away.
        assert r["station"] in ("KGTU", "KEDC")
        assert 12 < r["station_km"] < 22
        assert {s for s, _ in r["stations"][:2]} == {"KGTU", "KEDC"}
        assert r["stations"][0][1] <= r["stations"][1][1]

    def test_bare_word_is_not_a_substring_match(self):
        r = resolver.resolve("more")                        # was Skidmore, TX (substring)
        assert r is None or r["name"].upper().startswith("MORE")   # a prefix match (Moreno Valley) is fine
        assert resolver.resolve("san marc")["name"] == "San Marcos, TX"
        assert resolver.resolve("georget")["name"].startswith("Georgetown")

    def test_station_query_keeps_polygon_zone(self):
        r = resolver.resolve("KAUS")
        assert r["zones"][0] == "TXZ192"
        assert r["station_km"] == 0.0

    def test_station_id_with_digits(self):
        # 140 stations in the table carry digits (K1A6, KC09); a bare number is not one.
        assert resolver.resolve("K1A6")["station"] == "K1A6"
        assert resolver.resolve("kc09")["station"] == "KC09"
        assert resolver.resolve("1234") is None
        assert resolver.resolve("kyle")["station"] != "KYLE"


# -- Services -----------------------------------------------------------------


def _store_with(*records):
    store = WeatherStore()
    store.ingest(list(records))
    return store


def _metar_product(icao: str, line: str, age_min: int = 10, seq: int = 1) -> dict:
    ts = datetime.now(timezone.utc) - timedelta(minutes=age_min)
    # The report's own DDHHMMZ group is its time; `age_min` is meant for the report, so
    # the group is stamped from `ts` rather than left as whatever the test typed.
    line = re.sub(r"^([A-Z0-9]{4}\s+(?:COR\s+)?)\d{6}Z", rf"\g<1>{ts:%d%H%M}Z", line)
    return {
        "filename": f"A_SAUS70KWBC{ts:%d%H%M}_C_KWIN_{ts:%Y%m%d%H%M%S}_{seq:06d}-2-SAHOURLY.TXT",
        "raw_text": f"SAUS70 KWBC {ts:%d%H%M}\r\r\nMETAR\r\r\n{line}=\r\r\n",
    }


class TestObservation:
    def test_skips_silent_nearest_station(self):
        # Only the second-nearest station has a METAR; it must be chosen.
        loc = resolver.resolve("Round Rock, TX")
        second = loc["stations"][1][0]
        store = _store_with(_metar_product(second, f"{second} 131855Z 18005G16KT 10SM FEW050 36/21 A2999"))
        ob = services.observation_for(store, loc)
        assert ob is not None and ob.station == second
        # The group is stamped from the product's time, so the minutes agree with observed_at.
        assert ob.temp_f == 97 and ob.wind_gust_mph == 18
        assert ob.obs_utc_min == ob.observed_at.hour * 60 + ob.observed_at.minute

    def test_skips_stale_station(self):
        loc = resolver.resolve("Round Rock, TX")
        first, second = loc["stations"][0][0], loc["stations"][1][0]
        store = _store_with(
            _metar_product(first, f"{first} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=300, seq=1),
            _metar_product(second, f"{second} 131855Z 18005KT 10SM CLR 36/21 A2999", age_min=5, seq=2),
        )
        ob = services.observation_for(store, loc)
        assert ob.station == second

    def test_text_and_bytes_agree(self):
        loc = resolver.resolve("Round Rock, TX")
        st, km = loc["stations"][0]
        store = _store_with(_metar_product(st, f"{st} 131855Z 16010G15KT 10SM BKN055 35/21 A3001"))
        ob = services.observation_for(store, loc)
        text = render_text.observation(loc, ob)
        from meshcore_weather.protocol.meshwx import unpack_observation
        wire = unpack_observation(ob.to_bytes())
        assert "95F" in text and wire["temp_f"] == 95
        assert f"{st} {km:.0f}km" in text and wire["location"]["station"] == st
        assert wire["wind_gust_mph"] == 17 and "g17" in text
        assert len(text) <= render_text.MAX_DM


class TestForecast:
    @pytest.fixture(autouse=True)
    def _clock(self, monkeypatch):
        # The fixture was issued 13 Sep 18:51Z, and the days before "today"
        # are left out of a forecast: today is that day.
        monkeypatch.setattr(services, "_now", lambda: datetime(2026, 9, 13, 19, 0, tzinfo=timezone.utc))

    @pytest.fixture
    def store(self):
        raw = (FIXTURES / "PFMEWX_20260913_1851Z.txt").read_bytes().decode("utf-8")
        return _store_with({
            "filename": fresh("A_FOUS54KEWX131851_C_KWIN_20260913185129_315409-3-PFMEWXTX.TXT"),
            "raw_text": raw,
        })

    def test_nearest_point_by_distance_not_zone(self, store):
        # Fixture holds the Austin (TXZ192) and Hondo (TXZ204) points. Kyle is
        # in Hays (TXZ191), which has no point of its own; it must still get
        # a forecast from the nearest point rather than nothing.
        fc = services.forecast_for(store, resolver.resolve("Kyle TX"))
        assert fc is not None
        assert fc.point_zone == "TXZ192"
        assert 25 < fc.distance_km < 45
        assert len(fc.periods) == 7

    def test_far_place_gets_no_forecast(self, store):
        assert services.forecast_for(store, resolver.resolve("Paris TX")) is None

    def test_text_and_bytes_agree(self, store):
        loc = resolver.resolve("Austin TX")
        fc = services.forecast_for(store, loc)
        text = render_text.forecast(loc, fc)
        from meshcore_weather.protocol.meshwx import unpack_forecast
        wire = unpack_forecast(fc.to_bytes())
        p0 = wire["periods"][0]
        assert f"{p0['high_f']}/{p0['low_f']}" in text
        assert len(wire["periods"]) == 7
        assert len(text) <= render_text.MAX_DM
        assert "issued" not in text                  # a current forecast does not say its age

    # 2026-10-01: the dish was down through two issuances, the newest Austin
    # forecast was 34 hours old, and "forecast lockhart TX" was told there was
    # no forecast point within 80 km.

    def test_a_forecast_is_kept_through_missed_issuances(self):
        from meshcore_weather.emwin.retention import is_expired
        now = datetime(2026, 10, 1, 16, 0, tzinfo=timezone.utc)
        assert not is_expired("PFM", now - timedelta(hours=34), now)
        assert is_expired("PFM", now - timedelta(hours=49), now)
        assert is_expired("AFD", now - timedelta(hours=13), now)    # everything else as before

    def test_an_old_forecast_starts_today_and_says_when_it_was_issued(self, store, monkeypatch):
        loc = resolver.resolve("Lockhart TX")
        current = services.forecast_for(store, loc)
        # 36 hours on: two of its days have gone by.
        later = datetime(2026, 9, 15, 7, 0, tzinfo=timezone.utc)
        monkeypatch.setattr(services, "_now", lambda: later)
        fc = services.forecast_for(store, loc)
        assert fc.stale and not current.stale
        assert fc.start_date.date() == later.date()
        assert [p["period_id"] for p in fc.periods] == list(range(len(fc.periods)))
        same_day = (fc.start_date - current.start_date).days
        assert same_day > 0 and fc.periods[0]["high_f"] == current.periods[same_day]["high_f"]
        monkeypatch.setattr(render_text, "_tz", lambda: ZoneInfo("America/Chicago"))
        text = render_text.forecast(loc, fc)
        assert text.startswith("Lockhart, TX (Austin Bergstrom 34km, issued Sun 1:51PM): Tue ")
        assert text.count("|") == 3                  # four days, so it still fits one packet
        assert len(text) <= render_text.MAX_DM

    def test_an_old_forecast_for_a_long_label_still_fits_one_packet(self, store, monkeypatch):
        # "Forecast 78664" went to two pages: the ZIP, the point's name and the
        # issue time left no room for four days.
        monkeypatch.setattr(services, "_now", lambda: datetime(2026, 9, 15, 7, 0, tzinfo=timezone.utc))
        for place in ("78664", "Lockhart TX", "Dripping Springs TX", "78620"):
            loc = resolver.resolve(place)
            fc = services.forecast_for(store, loc)
            text = render_text.forecast(loc, fc)
            assert len(text.encode()) <= render_text.MAX_DM, text
            assert ", issued " in text and text.count("|") <= 3
        # A label with room for three days gets three, not a second page.
        long_loc = dict(loc, name="Lake Travis Northshore Estates At The Hills, TX 78620")
        text = render_text.forecast(long_loc, fc)
        assert len(text.encode()) <= render_text.MAX_DM and text.count("|") == 2, text

    def test_a_point_nearby_with_no_forecast_held_is_not_called_far(self):
        empty = WeatherStore()
        loc = resolver.resolve("Lockhart TX")
        assert render_text.forecast(loc, services.forecast_for(empty, loc)) == \
            "Lockhart, TX: no recent forecast received"
        at_sea = dict(loc, lat=25.0, lon=-140.0)
        assert render_text.forecast(at_sea, None).endswith(": no forecast point within 80km")


class TestWarnings:
    def test_zone_match_and_text(self):
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        from tests.test_warnings import _npw_two_events
        store = _store_with({
            "filename": f"A_WWUS74KEWX{now:%d%H%M}_C_KWIN_{now:%Y%m%d%H%M%S}_310175-1-NPWEWXTX.TXT",
            "raw_text": _npw_two_events(now),
        })
        loc = resolver.resolve("Round Rock, TX")      # TXZ173 is in the NPW
        ws = services.warnings_for(store, loc)
        assert [w["vtec_etn"] for w in ws] == [10, 11]  # in-effect first, then upcoming
        text = render_text.warnings(loc, ws)
        assert text.startswith("2 active, Round Rock, TX: Heat Adv til ")
        assert len(text) <= render_text.MAX_DM
        assert services.warnings_for(store, resolver.resolve("Paris TX")) == []


def test_observation_text_leaves_out_groups_the_metar_did_not_carry():
    resolver.load()
    loc = resolver.resolve("Round Rock, TX")
    st, _km = loc["stations"][0]
    store = _store_with(_metar_product(st, f"{st} 131855Z VRB04KT 31/ FEW250"))
    ob = services.observation_for(store, loc)
    conditions = render_text.observation(loc, ob).split("): ", 1)[1]
    assert conditions == "88F VRB5 few"
    assert ob.to_bytes()                                    # the v4 packer still fills its old defaults


class TestStaleObservation:
    """Nothing current within reach: the newest report up to twelve hours old
    is served with its age rather than nothing (owner, 2026-10-16: "Woodcreek,
    TX 78676: !Wind Adv til 7:00PM | 70/49 20%" read as complete with no
    observation at all and a five-hour-old forecast)."""

    def test_the_newest_stale_report_stands_in_when_nothing_is_fresh(self):
        loc = resolver.resolve("Round Rock, TX")
        first, second = loc["stations"][0][0], loc["stations"][1][0]
        store = _store_with(
            _metar_product(first, f"{first} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=400, seq=1),
            _metar_product(second, f"{second} 131855Z 18005KT 10SM CLR 36/21 A2999", age_min=300, seq=2),
        )
        ob = services.observation_for(store, loc)
        # The newest, not the nearest: five hours old beats nearly seven.
        assert ob is not None and ob.station == second and ob.stale
        assert 299 <= ob.age_min <= 301

    def test_a_fresh_report_is_never_flagged_and_still_wins(self):
        loc = resolver.resolve("Round Rock, TX")
        first, second = loc["stations"][0][0], loc["stations"][1][0]
        store = _store_with(
            _metar_product(first, f"{first} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=300, seq=1),
            _metar_product(second, f"{second} 131855Z 18005KT 10SM CLR 36/21 A2999", age_min=5, seq=2),
        )
        ob = services.observation_for(store, loc)
        assert ob.station == second and not ob.stale

    def test_over_twelve_hours_is_nothing(self):
        loc = resolver.resolve("Round Rock, TX")
        st = loc["stations"][0][0]
        store = _store_with(_metar_product(st, f"{st} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=13 * 60))
        assert services.observation_for(store, loc) is None
        assert render_text.observation(loc, None) == "Round Rock, TX: no current obs within 12h of nearby stations"
        assert render_text.summary(loc, None, [], None) == "Round Rock, TX: no data yet"

    def test_the_replies_say_how_old_it_is(self):
        loc = resolver.resolve("Round Rock, TX")
        st, km = loc["stations"][0]
        store = _store_with(_metar_product(st, f"{st} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=5 * 60 + 20))
        ob = services.observation_for(store, loc)
        assert ob.stale
        text = render_text.observation(loc, ob)
        assert f"({st} {km:.0f}km, 5h old): 86F dp68 SSE12 clear 10mi 30.01" in text
        assert text.startswith("Round Rock, TX ")
        wx = render_text.summary(loc, ob, [], None)
        assert wx == f"Round Rock, TX: 86F dp68 SSE12 clear ({st} {km:.0f}km, 5h old)"
        assert len(wx) <= render_text.MAX_DM
        # A current report reads exactly as before.
        fresh = services.observation_for(store, loc, max_age_min=6 * 60)
        assert not fresh.stale
        assert render_text.summary(loc, fresh, [], None) == f"Round Rock, TX: 86F dp68 SSE12 clear ({st} {km:.0f}km)"

    def test_an_old_forecast_says_when_it_was_issued_in_the_summary(self):
        loc = resolver.resolve("Round Rock, TX")
        issued = datetime.now(timezone.utc) - timedelta(hours=5)
        period = {"period_id": 0, "high_f": 70, "low_f": 49, "precip_pct": 20, "sky_code": 0}
        fc = services.Forecast(point_name="Austin Bergstrom", point_zone="TXZ192", distance_km=34.0,
                               issued_at=issued, source="PFM", periods=[period], stale=True)
        text = render_text.summary(loc, None, [], fc)
        assert text == f"Round Rock, TX: 70/49 20% fc issued {render_text._when(issued, render_text.tz_for_loc(loc))}"
        assert len(text) <= render_text.MAX_DM
        current = services.Forecast(point_name="Austin Bergstrom", point_zone="TXZ192", distance_km=34.0,
                                    issued_at=issued, source="PFM", periods=[period])
        assert render_text.summary(loc, None, [], current) == "Round Rock, TX: 70/49 20%"

    def test_the_metar_reply_serves_a_stale_report_and_says_how_old(self):
        # "metar <place>" is render_text.raw_metar over services.raw_metar_for:
        # the same twelve hours, the same label.
        loc = resolver.resolve("Round Rock, TX")
        st, km = loc["stations"][0]
        store = _store_with(_metar_product(st, f"{st} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=5 * 60 + 20))
        found = services.raw_metar_for(store, loc)
        assert found is not None and found[0] == st
        text = render_text.raw_metar(loc, found)
        assert text.startswith(f"METAR ({st} {km:.0f}km, 5h old) {st} ")
        # The station asked for by name: no distance, still the age.
        assert render_text.raw_metar(loc, (st, 0.0, found[2])).startswith(f"METAR (5h old) {st} ")
        # A current one reads as before.
        fresh = _store_with(_metar_product(st, f"{st} 131855Z 16010KT 10SM CLR 30/20 A3001", age_min=10))
        assert render_text.raw_metar(loc, services.raw_metar_for(fresh, loc)).startswith(f"METAR ({st} {km:.0f}km) {st} ")
        old = _store_with(_metar_product(st, f"{st} 131355Z 16010KT 10SM CLR 30/20 A3001", age_min=13 * 60))
        assert services.raw_metar_for(old, loc) is None
        assert render_text.raw_metar(loc, None) == "Round Rock, TX: no METAR within 12h from nearby stations"

    def test_a_station_asked_for_by_name_answers_with_its_own_report(self):
        # 2026-10-19: "metar KLAX" answered with Hawthorne's (KHHR) newer report.
        # A METAR is one airport's; the reply says how old it is, as `>metar` does.
        loc = resolver.resolve("KLAX")
        near = loc["stations"][1][0]
        store = _store_with(
            _metar_product("KLAX", "KLAX 191353Z 25008KT 10SM CLR 20/12 A2995", age_min=155, seq=1),
            _metar_product(near, f"{near} 191553Z 25008KT 10SM CLR 21/12 A2995", age_min=35, seq=2),
        )
        found = services.raw_metar_for(store, loc)
        assert found[0] == "KLAX" and render_text.raw_metar(loc, found).startswith("METAR (2h old) KLAX ")
        # A place still gets the nearest current report.
        place = dict(loc, stations=[(s, km + 1.0) for s, km in loc["stations"]])
        assert services.raw_metar_for(store, place)[0] == near
        # A station with nothing in twelve hours: a neighbour, named.
        silent = _store_with(_metar_product(near, f"{near} 191553Z 25008KT 10SM CLR 21/12 A2995", age_min=35))
        assert services.raw_metar_for(silent, loc)[0] == near


# -- Rain roundups and storm report wording ---------------------------------------------------


ROUNDUP = """\
ASUS44 KMAF 231800
RWRMAF
REGIONAL WEATHER ROUNDUP
NATIONAL WEATHER SERVICE MIDLAND/ODESSA TX
1200 PM CST WED DEC 23 2026

TXZ061-231900-
CITY           SKY/WX    TMP DP  RH WIND       PRES   REMARKS
MARATHON       LGT RAIN  77  70  79 E10       29.95F
MARFA          HVY RAIN  51  50  96 SE6       29.90F
ALPINE         TSTM      60  58  93 S9        29.91F
SANDERSON*     DRIZZLE   55  54  96 S3        29.92F
PECOS          FRZ RAIN  31  30  96 N9        30.02F
FT STOCKTON    RAIN     N/A N/A N/A SE7       30.02R
WINK           LGT RAIN72  70  94 W10G18    29.58R
OzonaLGT RAIN  66  65  95 CALM      29.78S
HELI 3         RAIN      52  48  87 S3        30.07R
GUADALUPE PASS LGT SNOW  28  27  96 W20       29.80F
VAN HORN       SNOW      30  29  96 W9        29.80F
BRENHAM        DRZL/FOG  67  67  99 CALM      29.54R VSB 1/4
KNOX CITY 3NW  RAIN      65  48  54 W48G68    29.44F
KERMIT         MIX PCPN  33  32  96 W9        29.80F
MIDLAND        CLOUDY    50  45  81 S7        30.09F LGT RAIN
$$
"""


def _roundup_store(text: str) -> WeatherStore:
    store = WeatherStore()
    store.ingest([{"filename": fresh("A_ASUS44KMAF231800_C_KWIN_20261223180100_000001-3-RWRMAFTX.TXT"),
                   "raw_text": text.replace("\n", "\r\r\n")}])
    return store


def _roundups(*issues: tuple[int, str], state: str = "TX") -> str:
    """The `rain` reply from roundups of (minutes old, table rows), put in the
    store in the order given."""
    from meshcore_weather.core import render_text, services
    now, store = datetime.now(timezone.utc), WeatherStore()
    store.ingest([{
        "filename": f"A_ASUS44KMAF231800_C_KWIN_{now - timedelta(minutes=age):%Y%m%d%H%M%S}_{n:06d}-3-RWRMAF{state}.TXT",
        "raw_text": ("ASUS44 KMAF 231800\nRWRMAF\n\nTXZ061-231900-\n"
                     "CITY           SKY/WX    TMP DP  RH WIND       PRES   REMARKS\n"
                     + rows + "\n$$\n").replace("\n", "\r\r\n"),
    } for n, (age, rows) in enumerate(issues)])
    return render_text.rain(f"in {state}", services.rain_for(store, state=state))


def test_rain_that_has_stopped_is_not_reported_from_an_older_roundup():
    wet, dry = "MARFA          LGT RAIN  51  50  96 SE6", "MARFA          CLOUDY    52  50  93 SE6"
    for issues in (((180, wet), (5, dry)), ((5, dry), (180, wet))):          # whichever came in first
        assert _roundups(*issues) == "No rain reported in TX"
    assert _roundups((180, dry), (5, wet)) == "Rain in TX (1): Marfa lgt rain 51F"
    # The newest words and temperature, not the first held.
    assert _roundups((65, wet), (5, "MARFA          HVY RAIN  48  47  96 SE9")) == "Rain in TX (1): Marfa hvy rain 48F"
    # A marker before the city, or the columns run together, does not make it another city.
    assert _roundups((65, "-EAGLE CREEK   LGT RAIN  57  44  62 S9"),
                     (5, "EAGLE CREEK    CLOUDY    57  44  62 S9")) == "No rain reported in TX"
    assert _roundups((5, "MONTGOMERY     LGTRAIN  63  60  90 S9")) == "Rain in TX (1): Montgomery lgt rain 63F"


def test_rain_keeps_a_city_the_newest_roundup_does_not_list():
    """An office sends several roundups, each with its own cities."""
    assert _roundups((8, "MARFA          LGT RAIN  51  50  96 SE6"), (5, "MIDLAND        CLOUDY    50  45  81 S7")) \
        == "Rain in TX (1): Marfa lgt rain 51F"
    # A longer name that starts the same is another city.
    assert _roundups((8, "MIDLAND        LGT RAIN  51  50  96 SE6"), (5, "MIDLAND AIRPK  CLOUDY    50  45  81 S7")) \
        == "Rain in TX (1): Midland lgt rain 51F"


def test_rain_from_a_station_that_went_silent_lasts_two_hours():
    wet, silent = "MARFA          LGT RAIN  51  50  96 SE6", "MARFA          NOT AVBL"
    assert _roundups((60, wet), (5, silent)) == "Rain in TX (1): Marfa lgt rain 51F"
    assert _roundups((300, wet), (120, silent), (5, silent)) == "No rain reported in TX"
    assert _roundups((90, wet), (60, wet.replace("LGT RAIN", "CLOUDY  ")), (5, silent)) == "No rain reported in TX"
    # The same said with "N/A" (which a long name pushes aside) or with nothing.
    for city, row in (("MARFA", "MARFA            N/A    N/A N/A N/A MISG        N/A"),
                      ("MARFA AIRPORT", "MARFA AIRPORT N/A    N/A N/A N/A MISG        N/A"),
                      ("MARFA", "MARFA                   N/A N/A N/A MISG        N/A"),
                      ("MARFA", "MARFA")):
        rain = f"{city:<15}LGT RAIN  51  50  96 SE6"
        assert _roundups((60, rain), (5, row)) == f"Rain in TX (1): {city.title()} lgt rain 51F"
        assert _roundups((300, rain), (120, row), (5, row)) == "No rain reported in TX"
    # With a temperature the station is reporting, and no rain.
    for dry in ("MARFA            N/A     51  50  96 SE6", "MARFA            N/A     -5  -9  82 SE6",
                "MARFA          CLOUDY   N/A N/A N/A SE6", "MARFA                    51  50  96 SE6"):
        assert _roundups((60, wet), (5, dry)) == "No rain reported in TX"


def test_rain_older_than_the_newest_roundup_by_two_hours_is_left_out():
    wet, other = "MARFA          LGT RAIN  51  50  96 SE6", "MIDLAND        CLOUDY    50  45  81 S7"
    assert _roundups((100, wet), (5, other)) == "Rain in TX (1): Marfa lgt rain 51F"
    assert _roundups((130, wet), (5, other)) == "No rain reported in TX"
    # Newer rows under a neighbour's heading do not speak for this state's
    # city, but they do not keep it either.
    under = "$$\n...NEW MEXICO...\nCITY           SKY/WX    TMP DP  RH WIND       PRES   REMARKS\nMARFA          CLOUDY    52  50  93 SE6"
    assert _roundups((180, wet), (5, f"{other}\n{under}")) == "No rain reported in TX"


def test_rain_keeps_the_whole_weather_phrase_and_leaves_snow_out():
    from meshcore_weather.core import render_text, services
    text = render_text.rain("in TX", services.rain_for(_roundup_store(ROUNDUP), state="TX"))
    assert text == ("Rain in TX (11): Marathon lgt rain 77F; Marfa hvy rain 51F; Alpine tstm 60F; "
                    "Sanderson drizzle 55F; Pecos frz rain 31F; Ft Stockton rain; Wink lgt rain 72F; "
                    "Ozona lgt rain 66F; Heli 3 rain 52F; "
                    "Brenham drzl 67F; Knox City 3nw rain 65F")


def test_snow_alone_is_not_rain():
    from meshcore_weather.core import render_text, services
    snow = "\n".join(l for l in ROUNDUP.splitlines() if "RAIN" not in l and "TSTM" not in l and "DR" not in l)
    ro = services.rain_for(_roundup_store(snow + "\n"), state="TX")
    assert render_text.rain("in TX", ro) == "No rain reported in TX"


def test_non_thunderstorm_wind_damage_is_wind_damage():
    from types import SimpleNamespace
    from meshcore_weather.core import render_text
    events = ("Non-Tstm Wnd Dmg", "Tstm Wnd Dmg", "Non-Tstm Wnd Gst", "Tstm Wnd Gst")
    sr = SimpleNamespace(entries=[{"event": e, "location": "Billings", "mag": "", "state": "MT"} for e in events])
    assert render_text.storm_reports("in MT", sr, state="MT") == (
        "4 storm reports in MT: Wind Dmg Billings x2; Wind Billings; T-Wind Billings")


def test_rain_leaves_out_the_places_a_roundup_lists_from_other_states():
    """A roundup filed under one state carries neighbours' zones, regional and
    national tables, and rows that name their state (Los Angeles lists
    Honolulu). None of them is rain in the state asked."""
    from meshcore_weather.core import render_text, services
    head = "CITY           SKY/WX    TMP DP  RH WIND       PRES   REMARKS\n"
    text = ("ASUS46 KLOX 231800\nRWRLOX\nSOUTHERN CALIFORNIA WEATHER ROUNDUP\n"
            "NATIONAL WEATHER SERVICE LOS ANGELES/OXNARD CA\n\n"
            "CAZ041-087-231900-\nLOS ANGELES COUNTY COAST\n\n" + head +
            "LONG BEACH     LGT RAIN  58  55  90 S6        29.95F\n$$\n\n"
            "NVZ020-231900-\nLAS VEGAS VALLEY\n\n" + head +
            "HENDERSON      RAIN      48  44  86 N5        30.05R\n$$\n\n"
            "NORTH SAN DIEGO COUNTY\n\n" + head +
            "OCEANSIDE      RAIN      57  55  93 S7        29.96F\n$$\n\n"
            "ELSEWHERE ACROSS THE WESTERN UNITED STATES AND MEXICO\n\n" + head +
            "PORTLAND, OR   RAIN      41  38  89 E8        30.28S\n"
            "SEATTLE        LGT RAIN  36  31  82 CALM      30.25R\n$$\n\n"
            "REGIONAL REPORTS\n\n" + head +
            "TIJUANA        DRIZZLE   55  54  96 W9        30.08R\n$$\n\n"
            "Regional Reports...WY/CO/ID/WA/OR\n\n" + head +
            "BOISE          RAIN      38  35  89 N8        30.13R\n$$\n\n"
            "...OTHER LOCATIONS IN CALIFORNIA...\n\n" + head +
            "HONOLULU, HI   HVY RAIN  78  70  76 E17       30.02F\n"
            "LAS VEGAS NV   TSTM      48  40  74 N20       30.05R\n"
            "BISHOP         TSTM      40  33  76 N9        30.11R\n$$\n")
    now = datetime.now(timezone.utc)
    store = WeatherStore()
    store.ingest([{"filename": f"A_ASUS46KLOX231800_C_KWIN_{now:%Y%m%d%H%M%S}_000001-3-RWRLOXCA.TXT",
                   "raw_text": text.replace("\n", "\r\r\n")}])
    reply = render_text.rain("in CA", services.rain_for(store, state="CA"))
    assert reply == "Rain in CA (3): Long Beach lgt rain 58F; Oceanside rain 57F; Bishop tstm 40F"


def test_a_roundup_heading_names_states_by_name_code_or_list():
    from meshcore_weather.core.services import _heading_is_ours as ours
    assert ours("...OTHER LOCATIONS IN NEW MEXICO...", "TX") is False
    assert ours("...IN SOUTHWEST TEXAS AND SOUTHEAST NEW MEXICO...", "TX") is True
    assert ours(".........EASTERN SC.........", "NC") is False
    assert ours("REGIONAL REPORTS...DAKOTAS/MN", "MT") is False
    assert ours("*****  WEATHER ELSEWHERE ACROSS MINNESOTA  *****", "MN") is True
    assert ours("*****  SOME NATIONAL WEATHER *****", "ND") is False
    assert ours("_____REGIONAL QUEBEC LOCATIONS_____", "VT") is False
    assert ours("WEATHER FOR THE TENNESSEE VALLEY", "AL") is None      # a valley, not the state
    assert ours("...KANSAS CITY METRO...", "MO") is None
    assert ours("*****  OTHER AIRPORT OBSERVATIONS IN OUR AREA  *****", "ND") is None   # "IN" is a word
    assert ours("EASTERN WEST VIRGINIA", "VA") is False
