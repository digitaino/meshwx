"""parse_metar: the one sky code a report is sent with, and its temperatures."""

import pytest

from meshcore_weather.protocol.encoders import parse_metar
from meshcore_weather.protocol.meshwx import (
    SKY_BROKEN, SKY_CLEAR, SKY_DRIZZLE, SKY_FEW, SKY_FOG, SKY_HAZE, SKY_MIST,
    SKY_OVERCAST, SKY_RAIN, SKY_SMOKE, SKY_SNOW, SKY_THUNDERSTORM,
)


def _sky(groups: str, temp: str = "12/10") -> int | None:
    return parse_metar(f"KAUS 221153Z AUTO 18005KT {groups} {temp} A2990 RMK AO2")["sky_code"]


def _temps(temp: str, remarks: str) -> tuple:
    f = parse_metar(f"KAUS 221153Z 18005KT 10SM CLR {temp} A2990 {remarks}")
    return f["temp_f"], f["dewpoint_f"]


@pytest.mark.parametrize("groups, sky", [
    ("2 1/2SM BR", SKY_MIST),                    # no cloud group at all
    ("4SM BR CLR", SKY_MIST),
    ("4SM BR FEW010", SKY_FEW),                  # mist never replaces a cloud cover
    ("6SM BR SCT008 OVC050", SKY_OVERCAST),
    ("4SM -RA BR CLR", SKY_RAIN), ("4SM BR -RA CLR", SKY_RAIN),
    ("2SM -SN BR", SKY_SNOW), ("2SM BR -DZ", SKY_DRIZZLE),
    ("4SM VCTS BR", SKY_THUNDERSTORM), ("1/2SM FG BR", SKY_FOG),
    ("4SM TSBR OVC010", SKY_THUNDERSTORM), ("5SM HZ BR CLR", SKY_HAZE),
])
def test_mist_is_sent_only_where_it_replaces_nothing(groups, sky):
    assert _sky(groups) == sky


@pytest.mark.parametrize("groups, sky", [
    ("1/2SM FZFG OVC002", SKY_FOG), ("8SM BCFG FEW004", SKY_FOG),
    ("10SM MIFG CLR", SKY_FOG), ("3SM PRFG SCT001", SKY_FOG),
    ("1/2SM SN FZFG VV011", SKY_SNOW),
    ("10SM VCFG CLR", SKY_CLEAR), ("10SM VCFG", None),       # near the station, not at it
])
def test_qualified_fog_is_fog_at_the_station_only(groups, sky):
    assert _sky(groups) == sky


def test_a_hidden_sky_is_overcast():
    assert _sky("1/2SM VV004") == SKY_OVERCAST
    assert _sky("1/4SM BR VV///") == SKY_OVERCAST
    assert _sky("1/4SM FG VV001") == SKY_FOG


@pytest.mark.parametrize("groups, temp, sky", [
    ("5SM UP OVC008", "00/M01", SKY_SNOW), ("5SM -UP OVC033", "01/01", SKY_RAIN),
    ("5SM UP CLR", "M05/M07", SKY_SNOW), ("5SM TSUP OVC033", "01/01", SKY_THUNDERSTORM),
    ("5SM PL OVC008", "M02/M03", SKY_SNOW), ("5SM SHGS BKN020", "03/00", SKY_SNOW),
    ("5SM GR BKN020", "20/15", SKY_THUNDERSTORM), ("5SM SG OVC008", "M02/M03", SKY_SNOW),
])
def test_other_precipitation_takes_the_nearest_code(groups, temp, sky):
    assert _sky(groups, temp) == sky


def test_the_order_is_severity_not_the_code_number():
    # Drizzle is 11 and a thunderstorm 10; haze is 7 and fog 5.
    assert _sky("4SM VCTS -DZ OVC010") == _sky("4SM -DZ VCTS OVC010") == SKY_THUNDERSTORM
    assert _sky("1/2SM HZ FG") == SKY_FOG
    assert _sky("4SM RASN OVC010") == SKY_SNOW
    assert _sky("5SM FU OVC010") == SKY_SMOKE
    assert _sky("10SM VCSH SCT020 BKN040") == 3
    assert _sky("10SM") is None


@pytest.mark.parametrize("group", ["DU", "SA", "BLDU", "BLSA", "SQ"])
def test_dust_sand_and_squalls_set_no_code(group):
    assert _sky(f"5SM {group}") is None              # unknown, not clear
    assert _sky(f"5SM {group} BKN040") == SKY_BROKEN


def test_temperatures_use_the_tenths_in_the_remarks():
    assert _temps("23/13", "RMK AO2 SLP123 T02330128") == (74, 55)      # whole degrees: 73, 55
    assert _temps("M01/M03", "RMK AO2 T10061033 $") == (31, 26)         # whole degrees: 30, 27
    assert _temps("23/13", "RMK AO2") == (73, 55)
    assert _temps("22/", "RMK AO2 T0225") == (72, None)
    assert _temps("22/", "RMK AO2 T0225////") == (72, None)


def test_malformed_or_contradicting_tenths_are_ignored():
    for group in ("T0233012", "T02330", "T92330128", "TSNO", "T0A330128"):
        assert _temps("23/13", f"RMK AO2 {group}") == (73, 55)
    assert _temps("M03/M04", "RMK A02 T00331039") == (27, 25)           # wrong sign on the temperature only
    assert _temps("14/11", "RMK AO2 T01830111") == (57, 52)
    assert _temps("23/13", "T02330128") == (73, 55)                     # not in the remarks
