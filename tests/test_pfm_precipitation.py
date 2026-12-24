"""Snow, ice, wind class and rain chance in the daily forecast.

The product is a real one, trimmed to one point: Jackman ME, issued 3:55 PM
EST Tue Dec 22 2026, with freezing rain, rain and snow on Friday and wind
classes in its 6-hourly table."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from meshcore_weather.core import render_text, services
from meshcore_weather.parser.pfm import (
    PFMPoint,
    PFMSlot,
    _classify_row,
    _parse_point_tables,
    _split_glued_headers,
    downsample_to_daily,
    parse_pfm,
)
from meshcore_weather.parser.weather import WeatherStore
from meshcore_weather.protocol import v5
from meshcore_weather.protocol import v5_builders as b

RAIN, SNOW, THUNDER, DRIZZLE, FOG = 8, 9, 10, 11, 5
ICE_FLAG, SNOW_FLAG, WIND_FLAG, FOG_FLAG = 0x10, 0x40, 0x08, 0x04     # ice and snow go out as wintry


@pytest.fixture
def jackman():
    path = next((Path(__file__).parent / "fixtures" / "products").glob("*PFMGYXME*"))
    return parse_pfm(path.read_bytes().decode("utf-8", "replace"))[0]


def _day(offset=-5, **rows) -> PFMPoint:
    """One local day of 3-hourly slots; `rows` set on its 13:00 slot."""
    midnight = datetime(2026, 12, 25, tzinfo=UTC) - timedelta(hours=offset)
    slots = [PFMSlot(dt=midnight + timedelta(hours=h), interval_hours=3, temp_f=30, cloud="OV")
             for h in range(1, 24, 3)]
    for k, v in rows.items():
        setattr(slots[4], k, v)
    return PFMPoint("Test", 40.0, -80.0, tz_offset_hours=offset, slots=slots)


def _one(**rows):
    return downsample_to_daily(_day(**rows))[0]


def test_precipitation_row_labels():
    assert _classify_row("Snow           S  C  L") == "snow"
    assert _classify_row("Snowshwrs               C") == "snow"
    assert _classify_row("Snow shwrs              C") == "snow"
    assert _classify_row("Flurries       C") == "snow"
    assert _classify_row("Snow 12hr                 00-00") == "snow12"
    assert _classify_row("Sleet          C") == "ice"
    assert _classify_row("Frzg rain      D") == "ice"
    assert _classify_row("Frzg drzl      C") == "ice"
    assert _classify_row("Drizzle        C") == "drizzle"
    assert _classify_row("Sprinkles      C") == "drizzle"
    assert _classify_row("Rain shwrs     C") == "rain"


def test_a_snow_row_glued_to_the_rain_row_is_split():
    """AMA 2026-12-22, Guymon OK: "Rain shwrs  L  SSnowshwrs   D  D  C  S"."""
    lines = ["Date           12/22/26",
             "CST 3hrly     06 09 12 15 18 21 00 03",
             "UTC 3hrly     12 15 18 21 00 03 06 09",
             "Temp          45 33 27 25 23 21 24 29",
             "Rain shwrs     L  SSnowshwrs              D  D  C  S"]
    slots = _parse_point_tables(_split_glued_headers(lines), datetime(2026, 12, 22, 9, tzinfo=UTC))
    assert [s.rain for s in slots] == ["L", "S", "", "", "", "", "", ""]
    assert "D" in [s.snow for s in slots]


def test_sprinkles_are_drizzle():
    """A row of its own under "Rain shwrs", here glued to it as NWS
    sometimes sends rows."""
    lines = ["Date           12/22/26",
             "CST 3hrly     06 09 12 15 18 21 00 03",
             "UTC 3hrly     12 15 18 21 00 03 06 09",
             "Temp          45 43 47 45 43 41 44 39",
             "Clouds        OV OV OV OV OV OV OV OV",
             "Rain shwrs     S  C              SSprinkles            C  S  C        C"]
    slots = _parse_point_tables(_split_glued_headers(lines), datetime(2026, 12, 22, 9, tzinfo=UTC))
    assert [s.drizzle for s in slots] == ["", "", "C", "S", "C", "", "", "C"]
    assert [s.rain for s in slots] == ["S", "C", "", "", "", "", "S", ""]
    # Rain at another hour of the day still wins.
    assert _one(drizzle="C").sky_code == DRIZZLE
    pt = _day(drizzle="C")
    pt.slots[3].rain = "C"
    assert downsample_to_daily(pt)[0].sky_code == RAIN


@pytest.mark.parametrize("rows,sky,ice,snow", [
    ({"snow": "C"}, SNOW, False, True),
    ({"snow": "O"}, SNOW, False, True),
    ({"snow": "S"}, 4, False, False),                 # a slight chance is left out, as for rain
    ({"snow": "C", "rain": "D"}, SNOW, False, True),  # rain never hides snow
    ({"snow": "D", "tstm": "C"}, THUNDER, False, True),
    ({"ice": "C"}, RAIN, True, False),                # rain + wintry: clients show sleet
    ({"ice": "L", "rain": "D"}, RAIN, True, False),
    ({"ice": "L", "snow": "C"}, SNOW, True, True),
    ({"ice": "S", "rain": "C"}, RAIN, False, False),
    ({"rain": "O"}, RAIN, False, False),
    ({"drizzle": "C"}, DRIZZLE, False, False),
    ({"drizzle": "AR", "obvis": "F"}, DRIZZLE, False, False),
    ({"drizzle": "D", "rain": "C"}, RAIN, False, False),
    ({"obvis": "BS", "rain": "C"}, SNOW, False, True),
])
def test_sky_code_and_wintry_flags(rows, sky, ice, snow):
    d = _one(**rows)
    assert d.sky_code == sky
    assert bool(d.condition_flags & ICE_FLAG) is ice
    assert bool(d.condition_flags & SNOW_FLAG) is snow


def test_fog_at_another_hour_does_not_hide_snow(monkeypatch):
    """Clients pick the icon by thunder, wintry, fog flag, then sky code, so a
    snow code needs the wintry flag to survive a foggy morning."""
    pt = _day(snow="D")
    pt.slots[0].obvis = "PF"
    monkeypatch.setattr(services, "nearest_pfm_point", lambda store, lat, lon, **kw: (
        pt, type("P", (), {"timestamp": pt.slots[0].dt, "office": "GSP"})(), 0.0))
    monkeypatch.setattr(WeatherStore, "product_source", lambda self, prod=None: 1)
    p = v5.decode(b.forecast_message(1, 1, WeatherStore(), pt.lat, pt.lon))["periods"][0]
    assert p["sky"] == SNOW and p["wintry"] and p["fog"]


def test_snow_at_night_alone_does_not_mark_the_day():
    pt = _day()
    pt.slots[0].snow = "D"                             # 01:00 local
    d = downsample_to_daily(pt)[0]
    assert d.sky_code == 4 and not d.condition_flags & (ICE_FLAG | SNOW_FLAG)


def test_dense_fog_and_broken_cloud():
    for code in ("F+", "PF+"):
        d = _one(obvis=code)
        assert d.sky_code == FOG and d.condition_flags & FOG_FLAG
    pt = _day()
    for s in pt.slots:
        s.cloud = "BK"
    assert downsample_to_daily(pt)[0].sky_code == 3


def test_the_stronger_of_two_rows_wins():
    lines = ["Date           12/22/26",
             "EST 3hrly     07 10 13 16",
             "UTC 3hrly     12 15 18 21",
             "Snow           L  S  S  D",
             "Snowshwrs      S  C  S  C"]
    slots = _parse_point_tables(lines, datetime(2026, 12, 22, 9, tzinfo=UTC))
    assert [s.snow for s in slots] == ["L", "C", "S", "D"]


def test_real_product_with_freezing_rain_and_snow(jackman, monkeypatch):
    monkeypatch.setattr(services, "nearest_pfm_point", lambda store, lat, lon, **kw: (
        jackman, type("P", (), {"timestamp": jackman.issue_time, "office": "GYX"})(), 0.0))
    monkeypatch.setattr(WeatherStore, "product_source", lambda self, prod=None: 1)
    d = v5.decode(b.forecast_message(1, 1, WeatherStore(), jackman.lat, jackman.lon))
    # Wed .. Tue
    assert [p["sky"] for p in d["periods"]][:3] == [4, RAIN, SNOW]
    friday, monday = d["periods"][2], d["periods"][5]
    assert friday["wintry"] and monday["sky"] == SNOW and monday["wintry"]
    # Classes of the 00Z columns, Friday to Tuesday: GN GN LT GN GN, not the
    # night before's.
    assert [p["wind_mph"] for p in d["periods"][2:]] == [10, 10, 5, 10, 10]


def test_wind_class_steps_and_windy_flag():
    for char, step, windy in (("LT", 1, False), ("GN", 2, False), ("BZ", 4, False), ("WY", 5, False),
                              ("VW", 7, True), ("SD", 8, True), ("HF", 15, True), ("??", 0, False)):
        pt = _day()
        evening = next(s for s in pt.slots if pt.local_hour(s.dt) == 19)       # the 00Z column
        evening.wind_char, evening.wind_dir = char, "NW"
        d = downsample_to_daily(pt)[0]
        assert d.wind_speed_5mph == step, char
        assert bool(d.condition_flags & WIND_FLAG) is windy
        assert d.wind_dir_nibble == (14 if step else 0)


@pytest.mark.parametrize("offset,day_end", [(-4, 0), (-5, 0), (-6, 0), (-7, 0), (-8, 0), (-9, 0),
                                            (-10, 6), (10, 6)])
def test_twelve_hourly_columns_in_every_zone(offset, day_end):
    """The day's column is 00Z and the night's 12Z (06Z and 18Z in Hawaii and
    Guam), at 07 and 19 local in Eastern."""
    pt = _day(offset)
    d = date(2026, 12, 25)
    # The day ends at the column between 15 and 21 local on the 25th.
    end = next(t for t in (datetime(2026, 12, 24, day_end, tzinfo=UTC) + timedelta(days=k) for k in range(4))
               if pt.local_date(t) == d and pt.local_hour(t) >= 12)
    assert pt.half_day(end) == (d, True)
    assert pt.half_day(end + timedelta(hours=12)) == (d, False)
    assert pt.half_day(end - timedelta(hours=12)) == (d - timedelta(days=1), False)
    pt.slots += [PFMSlot(dt=end + timedelta(hours=h), interval_hours=6, pop_pct=p)
                 for h, p in ((-12, 90), (0, 20), (12, 40))]
    day = next(x for x in downsample_to_daily(pt) if x.local_date == d)
    assert day.precip_pct == 40               # not the 90 of the night before


def test_typed_forecast_names_snow_and_ice():
    loc = {"name": "Jackman, ME", "lat": 45.6, "lon": -70.3}

    def reply(**rows):
        d = _one(**rows)
        fc = services.Forecast(point_name="Jackman", point_zone="MEZ009", distance_km=0.0,
                               issued_at=datetime(2026, 12, 25, tzinfo=UTC), source="PFM",
                               periods=[d.to_encoder_dict()], start_date=datetime(2026, 12, 25))
        return render_text.forecast(loc, fc)
    assert reply(snow="L", rain="D").endswith("Fri 30/30 snow")
    assert reply(ice="L", rain="D").endswith("Fri 30/30 ice")
    assert reply(rain="D").endswith("Fri 30/30 rain")
