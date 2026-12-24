"""`>hwo` answers with the outlook it holds.

Regression: the branch read `ol.raw_text`, a field `services.Outlook` has
never had — it carries the product, not its text — so the guard was always
falsy and every `>hwo` fell through to Not available, however many outlooks
the store held.
"""

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from meshcore_weather.core import services
from meshcore_weather.geodata import resolver
from meshcore_weather.parser.weather import EMWINProduct, WeatherStore
from meshcore_weather.protocol import v5

HWO_TEXT = """\
FLUS41 KLWX 171000
HWOLWX
Hazardous Weather Outlook
National Weather Service Baltimore MD/Washington DC
600 AM EDT Thu Sep 17 2026

DCZ001-172200-
District of Columbia-
600 AM EDT Thu Sep 17 2026

This hazardous weather outlook is for the District of Columbia.

.DAY ONE...Today and tonight
Scattered showers and thunderstorms are expected this afternoon.
A few storms may produce gusty winds and heavy rainfall.

.DAYS TWO THROUGH SEVEN...Friday through Wednesday
Drier weather returns Friday and lasts into the weekend.

.SPOTTER INFORMATION STATEMENT...
Spotter activation is not expected.

$$
"""

LOC = {"zones": ["DCZ001"], "office": "LWX", "lat": 38.9, "lon": -77.0}


def _product(source: str = "sdr") -> EMWINProduct:
    return EMWINProduct(
        filename="A_FLUS41KLWX171000_C_KWIN_20260917100046_567967-1-HWOLWXDC.TXT",
        emwin_id="HWOLWXDC", product_type="HWO", orig="LWXDC", office="LWX",
        state="DC", timestamp=datetime(2026, 9, 17, 10, 0, tzinfo=timezone.utc),
        raw_text=HWO_TEXT, source=source)


def _app(text: str, store: WeatherStore) -> list[dict]:
    from meshcore_weather.protocol.broadcaster import AppResponder
    radio = MagicMock()
    radio._mc.self_info = {"public_key": "1d04" + "00" * 30}
    radio.send_channel_data = AsyncMock(return_value=True)
    asyncio.run(AppResponder(store, radio).handle_request(text, "app"))
    return [v5.decode(c.args[0]) for c in radio.send_channel_data.await_args_list]


def test_hwo_answers_with_the_outlooks_text(monkeypatch):
    store = WeatherStore()
    prod = _product()
    store._products[prod.filename] = prod
    monkeypatch.setattr(resolver, "resolve", lambda arg: LOC)
    monkeypatch.setattr(services, "outlook_for",
                        lambda store, loc: services.Outlook(zone="DCZ001", product=prod))

    msgs = _app(">hwo washington dc", store)

    assert msgs, "the bot sent nothing"
    assert [m["name"] for m in msgs] == ["text"] * len(msgs)
    assert msgs[0]["subject"] == v5.SUBJECT_HWO
    body = "".join(m["text"] for m in msgs)
    assert "thunderstorms" in body.lower()


def test_hwo_states_the_products_own_source(monkeypatch):
    store = WeatherStore()
    prod = _product(source="sdr")
    store._products[prod.filename] = prod
    monkeypatch.setattr(resolver, "resolve", lambda arg: LOC)
    monkeypatch.setattr(services, "outlook_for",
                        lambda store, loc: services.Outlook(zone="DCZ001", product=prod))

    msgs = _app(">hwo washington dc", store)

    assert all(m["source"] == v5.SOURCE_GOES for m in msgs)


def test_hwo_with_no_outlook_is_not_available(monkeypatch):
    monkeypatch.setattr(resolver, "resolve", lambda arg: LOC)
    monkeypatch.setattr(services, "outlook_for", lambda store, loc: None)

    msgs = _app(">hwo washington dc", WeatherStore())

    assert [m["name"] for m in msgs] == ["not_available"]
    assert msgs[0]["reason"] == v5.REASON_NO_DATA


# -- Each zone gets its own segment -----------------------------------------------------------

SEGMENTS = """\
FLUS41 KAKQ 231938
HWOAKQ
Hazardous Weather Outlook
National Weather Service Wakefield VA
238 PM EST Wed Dec 23 2026

MDZ021>025-NCZ012>017-VAZ048-
060>062-241945-
Dorchester-Louisa-

.DAY ONE...Tonight
Heavy rain inland.

.SPOTTER INFORMATION STATEMENT...
$$

NCZ102-VAZ098-241945-
Eastern Currituck-Virginia Beach-

.DAY ONE...Tonight
Tidal flooding on the coast.

$$
"""


def _held(text: str = SEGMENTS, awips: str = "HWOAKQVA") -> WeatherStore:
    """The outlook as the dish delivers it, with its CR CR LF line ends."""
    store = WeatherStore()
    received = datetime.now(timezone.utc)          # the store drops old products
    store.ingest([{"filename": f"A_FLUS41KAKQ231938_C_KWIN_{received:%Y%m%d%H%M%S}_291478-1-{awips}.TXT",
                   "raw_text": text.replace("\n", "\r\r\n")}])
    return store


def _loc(zone: str, wfo: str = "AKQ") -> dict:
    return {"name": f"Somewhere, {zone[:2]}", "zones": [zone], "wfos": [wfo], "lat": 36.8, "lon": -76.0}


def test_an_outlook_is_the_segment_that_lists_the_zone(monkeypatch):
    store = _held()
    for zone, words in (("VAZ048", "Heavy rain inland."), ("VAZ061", "Heavy rain inland."),   # a wrapped zone list
                        ("VAZ098", "Tidal flooding on the coast."), ("NCZ102", "Tidal flooding on the coast.")):
        assert services.outlook_for(store, _loc(zone)).summary_text().endswith(words), zone
    monkeypatch.setattr(resolver, "resolve", lambda arg: _loc("VAZ098"))
    body = "".join(m["text"] for m in _app(">hwo virginia beach va", store))
    assert "Tidal flooding" in body and "Heavy rain" not in body


def test_a_zone_in_a_later_segment_finds_a_neighbouring_offices_outlook():
    assert "Tidal" in services.outlook_for(_held(), _loc("NCZ102", wfo="MHX")).summary_text()


def test_a_zone_in_no_segment_is_not_given_another_areas_outlook(monkeypatch):
    assert services.outlook_for(_held(), _loc("VAZ099")) is None
    only = SEGMENTS.split("$$")[0] + "$$\n"
    # One segment for the office stands for a zone of a state it covers (an
    # office's list can be newer than the bot's), not for another state's.
    assert "Heavy rain" in services.outlook_for(_held(only), _loc("VAZ099")).summary_text()
    assert services.outlook_for(_held(only, "HWOAKQDE"), _loc("DEZ004")) is None
    monkeypatch.setattr(resolver, "resolve", lambda arg: _loc("VAZ099"))
    assert [m["name"] for m in _app(">hwo norfolk va", _held())] == ["not_available"]
