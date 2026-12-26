"""Radar (types 11 and 14, spec 13): the tile codec, reading a real EMWIN radar GIF, cutting a tile from it, and the
`>radar` request with its limits.

The two pictures under tests/fixtures/radar are as the dish received them on
20 September 2026: the Southern Plains mosaic with a squall line across north
Texas, and the Puerto Rico picture, whose corner is laid out differently.
tests/fixtures/radar_loop holds three earlier Southern Plains pictures of the
same day, received at 00:30, 01:00 and 01:15 UTC (pictures of 00:22, 00:58 and
01:08): the hour a loop is made of, with a gap in it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from meshcore_weather.config import settings
from meshcore_weather.protocol import v5
from meshcore_weather.protocol import v5_builders as b
from meshcore_weather.radar import RadarSource, cut_tile, describe, load_frames, read_picture
from meshcore_weather.radar.picture import _palette_levels, _read_scale, issue_time, received_time
from meshcore_weather.radar.service import RadarService
from meshcore_weather.radar.tiles import candidates, coarse_bounds, simplify, tile_span

BOT = 0x4C7A
FIXTURES = Path(__file__).parent / "fixtures" / "radar"
DAY = FIXTURES / "2026-09-20"
STHPL = next(DAY.glob("*-RADSTHPL.GIF"))
ALLPR = next(DAY.glob("*-RADALLPR.GIF"))
#: The moment the fixtures were new: two minutes after the dish got them.
NOW = datetime(2026, 9, 20, 23, 49, tzinfo=timezone.utc)
TAKEN_MIN = 29832458            # 2026-09-20 23:38 UTC

FRAMES = {f.id: f for f in load_frames()}
LOOP_ROOT = Path(__file__).parent / "fixtures" / "radar_loop"
#: Five minutes after the newest loop picture reached the dish.
LOOP_NOW = datetime(2026, 9, 20, 1, 21, tzinfo=timezone.utc)
#: A tile of STHPL whose cells do not fit a packet: south, west, zoom.
BUSY = (36, -95, 0)


@pytest.fixture(autouse=True)
def _audit_lines_go_nowhere_real(monkeypatch, tmp_path):
    """A tile sent in a test must not land in the operator's audit log."""
    from meshcore_weather.radar import audit
    monkeypatch.setattr(audit, "path", lambda: tmp_path / "radar_audit.jsonl")


# ---------------------------------------------------------------------------
# The lattice
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lat, lon, zoom, expected", [
    (30.27, -97.74, 0, (29, -99)),       # Austin: centre 30, -98
    (32.78, -96.80, 0, (32, -98)),       # Dallas: centre 33, -97
    (30.5, -97.5, 0, (30, -98)),         # a tie rounds up, in every language
    (-0.4, 0.4, 0, (-1, -1)),            # across the equator and Greenwich
    (30.27, -97.74, 1, (28, -100)),      # step 2
    (30.27, -97.74, 2, (28, -100)),      # step 4: centre 32, -96
    (30.27, -97.74, 3, (24, -104)),      # step 8: centre 32, -96
    (18.22, -66.59, 0, (17, -68)),       # Puerto Rico
])
def test_the_tile_for_a_coordinate(lat, lon, zoom, expected):
    assert v5.radar_tile(lat, lon, zoom) == expected


@pytest.mark.parametrize("zoom", range(4))
@pytest.mark.parametrize("lat,lon", [
    (30.267, -97.743),                   # Austin
    (32.78, -96.80),                     # Dallas
    (35.687, -105.938),                  # Santa Fe
    (18.466, -66.106),                   # San Juan
    (47.61, -122.33),                    # Seattle
    (64.84, -147.72),                    # Fairbanks
    (-0.4, 0.4),                         # across the equator and Greenwich
])
def test_the_middle_of_a_tile_in_whole_degrees_names_the_same_tile(lat, lon, zoom):
    """The app asks for a square by its middle, so the request does not say
    where in it the phone is."""
    south, west = v5.radar_tile(lat, lon, zoom)
    text = f"{south + (1 << zoom)},{west + (1 << zoom)} z{zoom} loop 0108 0058"
    place, asked_zoom, held = b.parse_radar_request(text)
    assert (asked_zoom, held) == (zoom, [68, 58])
    assert v5.radar_tile(*b.parse_latlon(place), zoom) == (south, west)


@pytest.mark.parametrize("zoom", range(4))
def test_a_place_is_never_near_the_edge_of_its_tile(zoom):
    span = tile_span(zoom)
    for lat, lon in [(30.27, -97.74), (47.61, -122.33), (25.76, -80.19), (64.84, -147.72), (-33.9, 151.2)]:
        south, west = v5.radar_tile(lat, lon, zoom)
        for value, edge in ((lat, south), (lon, west)):
            assert span / 4 <= value - edge <= 3 * span / 4


def test_zoom_out_of_range_is_refused():
    with pytest.raises(ValueError):
        v5.radar_tile(30, -97, 4)
    with pytest.raises(ValueError):
        v5.radar_tile(30, -97, -2)


# ---------------------------------------------------------------------------
# The codec
# ---------------------------------------------------------------------------


def _rows(n, cells=()):
    rows = [[0] * n for _ in range(n)]
    for r, c, level in cells:
        rows[r][c] = level
    return rows


def test_a_dry_tile_is_one_byte_of_cells():
    data = v5.encode_radar(7, BOT, taken_min=TAKEN_MIN, south=29, west=-99, zoom=0,
                           product=1, rows=_rows(32), source=v5.SOURCE_GOES)
    assert len(data) == 13 and data[3] == (v5.TYPE_RADAR << 4) | 0x4
    assert data[12] == 0                      # split bit 0, level 00, padding
    out = v5.decode(data)
    assert out["name"] == "radar" and out["size"] == 32 and not out["coarse"] and not out["partial"]
    assert (out["south"], out["west"], out["zoom"], out["product"]) == (29, -99, 0, 1)
    assert out["taken_min"] == TAKEN_MIN and out["source"] == v5.SOURCE_GOES and out["bounds"] is None
    assert out["rows"] == ["0" * 32] * 32


def test_the_quadtree_bit_order():
    """One heavy cell in the north-west corner of a 16 x 16 tile: split at 16,
    8, 4 and 2, north-west first each time."""
    data = v5.encode_radar(1, BOT, taken_min=1, south=0, west=0, zoom=0, product=0,
                           rows=_rows(16, [(0, 0, 3)]))
    assert data[3] & v5.FLAG_RADAR_COARSE
    bits = "".join(f"{byte:08b}" for byte in data[12:])
    # 16: split. 8 NW: split. 4 NW: split. 2 NW: split, then cells 11 00 00 00.
    # Then the three dry 2-squares, 4-squares and 8-squares, each `0 00`.
    assert bits.startswith("1" "1" "1" "1" "11000000" + "000" * 9)
    assert set(bits[4 + 8 + 27:]) <= {"0"}
    assert v5.decode(data)["rows"][0] == "3" + "0" * 15


def test_every_grid_round_trips():
    import random
    rng = random.Random(11)
    done = 0
    for _ in range(300):
        n = rng.choice((16, 32))
        rows = [[rng.choice((1, 1, 2, 3)) if rng.random() < 0.15 else 0 for _ in range(n)] for _ in range(n)]
        try:
            data = v5.encode_radar(1, BOT, taken_min=5, south=-10, west=170, zoom=3, product=14, rows=rows)
        except ValueError:
            assert n == 32                     # a coarse tile always fits
            continue
        out = v5.decode(data)
        assert out["rows"] == ["".join(map(str, r)) for r in rows]
        assert (out["south"], out["west"], out["zoom"], out["product"], out["size"]) == (-10, 170, 3, 14, n)
        done += 1
    assert done > 100


def test_the_worst_coarse_tile_still_fits():
    rows = [[(r * 7 + c * 3) % 4 for c in range(16)] for r in range(16)]
    assert len(v5.encode_radar(1, BOT, taken_min=5, south=0, west=0, zoom=0, product=0,
                               rows=rows, bounds=(0, 15, 0, 15))) <= v5.MAX_SEND


def test_partial_tiles_carry_their_bounds_and_nothing_outside_them():
    rows = _rows(16, [(2, 3, 1), (9, 11, 2)])
    data = v5.encode_radar(1, BOT, taken_min=5, south=24, west=-100, zoom=1, product=1,
                           rows=rows, bounds=(0, 9, 0, 15))
    assert data[3] & 0x3 == v5.FLAG_RADAR_COARSE | v5.FLAG_RADAR_PARTIAL
    assert list(data[12:16]) == [0, 9, 0, 15]
    assert v5.decode(data)["bounds"] == [0, 9, 0, 15]
    with pytest.raises(ValueError):            # an echo where the picture does not reach
        v5.encode_radar(1, BOT, taken_min=5, south=24, west=-100, zoom=1, product=1,
                        rows=_rows(16, [(12, 3, 1)]), bounds=(0, 9, 0, 15))


def test_a_cut_off_tree_is_refused_and_padding_is_not():
    data = v5.encode_radar(1, BOT, taken_min=5, south=0, west=0, zoom=0, product=0,
                           rows=_rows(32, [(5, 5, 2), (20, 9, 1)]))
    with pytest.raises(ValueError):
        v5.decode(data[:-2])
    assert v5.decode(data + b"\x00")["rows"] == v5.decode(data)["rows"]


def test_coarsening_keeps_the_strongest_cell():
    rows = _rows(32, [(0, 1, 1), (1, 0, 3), (31, 31, 2)])
    coarse = v5.radar_coarsen(rows)
    assert len(coarse) == 16 and coarse[0][0] == 3 and coarse[15][15] == 2
    assert sum(map(sum, coarse)) == 5


def test_the_vectors_include_a_real_tile():
    vectors = {v["name"]: v for v in json.loads(
        (Path(__file__).parent.parent / "docs" / "meshwx_v5_vectors.json").read_text())}
    tile = vectors["radar_tile"]
    assert len(tile["hex"]) // 2 == 131 and tile["decoded"]["taken_min"] == TAKEN_MIN
    assert vectors["not_available_radar"]["decoded"]["request"] == "x"
    assert vectors["request_radar"]["decoded"]["text"] == ">radar 32.780,-96.800"
    assert vectors["radar_tile_coarse_partial"]["decoded"]["bounds"] == [0, 9, 0, 15]


# ---------------------------------------------------------------------------
# Reading a picture
# ---------------------------------------------------------------------------


def test_file_names():
    assert received_time(STHPL.name) == datetime(2026, 9, 20, 23, 46, 44, tzinfo=timezone.utc)
    # The header says 11:45 on a 12-hour clock: 23:45.
    assert issue_time(STHPL.name, received_time(STHPL.name)) == datetime(2026, 9, 20, 23, 45, tzinfo=timezone.utc)
    midnight = "Z_QATA00KWBC211200_C_KWIN_20260921000133_818617-3-RADREFUS.GIF"
    assert issue_time(midnight, received_time(midnight)) == datetime(2026, 9, 21, 0, 0, tzinfo=timezone.utc)


def test_the_southern_plains_picture():
    picture = read_picture(STHPL, "RADSTHPL")
    assert picture is not None and picture.frame_ok
    assert picture.taken == datetime(2026, 9, 20, 23, 38, tzinfo=timezone.utc) and picture.taken_is_printed
    assert picture.levels.shape == (571, 600)
    assert (picture.levels[:24] == -1).all() and (picture.levels[-22:] == -1).all()
    assert 3000 < int((picture.levels > 0).sum()) < 12000       # a squall line, not a washout
    assert int((picture.levels == 3).sum()) > 50


@pytest.mark.parametrize("path", sorted([*FIXTURES.rglob("*.GIF"), *LOOP_ROOT.rglob("*.GIF")]),
                         ids=lambda p: p.name[-32:-4])
def test_each_block_of_the_scale_is_the_level_of_its_label(path):
    """The red block is 50 to 55 dBZ, but its first pixel is 49.4 or 49.8 by
    the formula, and read from there every pixel of it was moderate."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        index, palette = np.asarray(im), np.array(im.getpalette(), dtype=np.uint8).reshape(-1, 3)
    row = index[index.shape[0] - 20]
    levels = _palette_levels(palette, _read_scale(palette, row))

    def at(dbz):
        return int(levels[row[round(36 + (dbz + 30) * 2.38)]])

    assert [at(d) for d in (10, 17, 23, 32, 38, 47)] == [0, 0, 1, 1, 2, 2]
    assert [at(d) for d in (51, 52.5, 54, 57, 62)] == [3] * 5
    assert int(levels[row[225]]) == 3                           # where the block starts, blended or not


@pytest.mark.parametrize("edge, level", [((254, 47, 0), 3), ((252, 0, 0), 3), ((253, 136, 0), 2)])
def test_the_pixel_a_scale_block_starts_with_belongs_to_the_nearer_colour(edge, level):
    """In many pictures the pixel at 49.4 dBZ is mostly red with some of the
    orange before it, and the same blend rims every heavy core on the map."""
    import numpy as np
    palette = np.array([(251, 151, 0), edge, (249, 0, 0)], dtype=np.uint8)
    row = np.zeros(400, dtype=np.uint8)
    row[225], row[226:240] = 1, 2
    assert list(_palette_levels(palette, _read_scale(palette, row)))[1:] == [level, 3]


def test_a_scale_block_is_read_at_its_middle():
    import numpy as np
    palette = np.array([[0, 0, 0], [250, 0, 0], [253, 136, 0]], dtype=np.uint8)
    row = np.zeros(400, dtype=np.uint8)
    row[223], row[225:238], row[250] = 2, 1, 1
    scale = _read_scale(palette, row)
    assert len(scale) == 15                                     # black is not part of the scale
    assert scale[0][1] == pytest.approx(-30 + (223 - 36) / 2.38)            # one pixel: its own dBZ
    assert {round(d, 2) for _, d in scale[1:14]} == {round(-30 + (231 - 36) / 2.38, 2)}
    assert scale[14][1] == pytest.approx(-30 + (250 - 36) / 2.38)           # the same colour, not the same block


def test_puerto_rico_prints_its_time_elsewhere_and_it_is_still_read():
    picture = read_picture(ALLPR, "RADALLPR")
    assert picture is not None and picture.frame_ok and picture.taken_is_printed
    assert picture.taken == datetime(2026, 9, 20, 23, 38, tzinfo=timezone.utc)


def test_the_date_is_not_mistaken_for_the_time():
    """Found on the Pi the first evening: on the 21st the corner reads
    `09/21/2026 00:42 UTC`, and `09/21` is four digits spaced exactly like a
    time. It is not plausible at 00:46, so the reader used to give up and fall
    back to the issue time; at 09:30 it would have been believed. A slash is
    not a colon, and the time is the rightmost group."""
    import numpy as np
    from PIL import Image

    from meshcore_weather.radar.picture import read_stamp
    pacnw = next((FIXTURES / "2026-09-21").glob("*-RADPACNW.GIF"))
    assert read_stamp(np.asarray(Image.open(pacnw).convert("L"))) == [(0, 42)]
    picture = read_picture(pacnw, "RADPACNW")
    assert picture.taken_is_printed
    assert picture.taken == datetime(2026, 9, 21, 0, 42, tzinfo=timezone.utc)
    # Puerto Rico prints a local time after the UTC one: both are read, the
    # rightmost first, and only the UTC one is within reach of the receipt.
    assert read_stamp(np.asarray(Image.open(ALLPR).convert("L"))) == [(19, 38), (23, 38)]


def test_a_picture_under_the_wrong_product_is_not_trusted():
    assert read_picture(ALLPR, "RADSTHPL") is None              # 550 rows, not 571
    assert read_picture(STHPL, "RADNOPE") is None               # no mask
    wrong = read_picture(STHPL, "RADSMSVY")                     # same size, another map
    assert wrong is not None and not wrong.frame_ok


def test_a_damaged_gif_is_none(tmp_path):
    bad = tmp_path / STHPL.name
    bad.write_bytes(STHPL.read_bytes()[:3000])
    assert read_picture(bad, "RADSTHPL") is None


# ---------------------------------------------------------------------------
# Cutting a tile
# ---------------------------------------------------------------------------


def test_the_frames():
    assert [f.id for f in load_frames()][:2] == ["RADREFUS", "RADSTHPL"]
    assert len(FRAMES) == 15 and not FRAMES["RADALLGU"].calibrated
    plains = FRAMES["RADSTHPL"]
    assert (plains.west, plains.east) == (-108, -92)
    # The Texas panhandle's corner, 36.5N 103.04W, is at pixel (186, 101).
    assert abs(plains.x(-103.04) - 186) < 1.5 and abs(plains.y(36.5) - 101.5) < 1.5


def test_the_best_product_for_a_tile():
    assert [f.id for f in candidates(list(FRAMES.values()), 32, -98, 0)][0] == "RADSTHPL"
    # South of the regional picture's edge only the national one holds the whole tile.
    assert [f.id for f in candidates(list(FRAMES.values()), 24, -100, 1)][0] == "RADREFUS"
    assert candidates(list(FRAMES.values()), 12, 144, 0) == []          # Guam is not calibrated
    assert candidates(list(FRAMES.values()), -34, 150, 0) == []         # Sydney


def test_dallas_under_the_squall_line():
    picture = read_picture(STHPL, "RADSTHPL")
    tile = cut_tile(picture, FRAMES["RADSTHPL"], 32, -98, 0)
    assert tile.bounds is None and 300 < tile.wet < 480
    vector = next(v for v in json.loads(
        (Path(__file__).parent.parent / "docs" / "meshwx_v5_vectors.json").read_text())
        if v["name"] == "radar_tile")
    # The vector is a packet that was sent with the scale's red block read as
    # moderate: the same cells are wet, and those of 50 to 55 dBZ are 2 in it.
    pairs = Counter((int(sent), cut) for old, new in zip(vector["decoded"]["rows"], tile.rows)
                    for sent, cut in zip(old, new))
    assert pairs == {(0, 0): 644, (1, 1): 269, (2, 2): 75, (3, 3): 6, (2, 3): 30}
    facts = describe(tile, 32.78, -96.80)
    assert facts["here"] == 1
    assert facts["heavy"][0] == 3 and 30 < facts["heavy"][1] < 60 and facts["heavy"][2] == "S"


def test_the_roads_are_not_rain():
    """Lubbock was clear, and I-27 runs through it in the scale's own 58 dBZ red."""
    picture = read_picture(STHPL, "RADSTHPL")
    tile = cut_tile(picture, FRAMES["RADSTHPL"], 33, -103, 0)
    assert tile.wet == 0
    assert describe(tile, 33.58, -101.85) == {"here": 0, "nearest": None, "heavy": None}


def test_a_tile_over_the_edge_is_partial():
    picture = read_picture(STHPL, "RADSTHPL")
    tile = cut_tile(picture, FRAMES["RADSTHPL"], 24, -100, 1)          # the picture stops at 24.6N
    row0, row1, col0, col1 = tile.bounds
    assert (row0, col0, col1) == (0, 0, 31) and 20 <= row1 < 31
    assert all(v == 0 for row in tile.rows[row1 + 1:] for v in row)
    assert describe(tile, 24.1, -98.0)["here"] is None                  # below the picture
    assert cut_tile(picture, FRAMES["RADSTHPL"], 40, -80, 0) is None    # nowhere near it


def test_coarse_bounds_move_inwards():
    assert coarse_bounds(None) is None
    assert coarse_bounds((0, 26, 0, 31)) == (0, 12, 0, 15)
    assert coarse_bounds((3, 31, 1, 30)) == (2, 15, 1, 14)
    assert coarse_bounds((5, 5, 0, 31)) is None


def _noise(tile, seed=5):
    """The tile with noise no real picture has, inside its bounds, to push it past the packet."""
    import random
    rng = random.Random(seed)
    r0, r1, c0, c1 = tile.bounds or (0, 31, 0, 31)
    return replace(tile, rows=[[rng.randrange(4) if r0 <= r <= r1 and c0 <= c <= c1 else 0 for c in range(32)]
                               for r in range(32)])


def _sent(tile, picture, frame):
    """The packet for a tile and its decoded rows, checked against what any simplified tile must be."""
    data = b.radar_message(9, BOT, tile, picture, frame)
    out = v5.decode(data)
    rows = [[int(v) for v in row] for row in out["rows"]]
    assert len(data) <= v5.MAX_SEND and out["size"] == 32 and not out["coarse"]
    assert out["bounds"] == (list(tile.bounds) if tile.bounds else None)
    assert v5._radar_pack(rows) == data[16 if tile.bounds else 12:]     # the one tree of this grid
    assert b.radar_message(9, BOT, tile, picture, frame) == data
    return data, rows


def _merged_squares(cut, sent, size=32, r=0, c=0):
    """The squares that were merged; every other cell must be as it was cut."""
    cells = [(y, x) for y in range(r, r + size) for x in range(c, c + size)]
    if all(cut[y][x] == sent[y][x] for y, x in cells):
        return []
    if len({sent[y][x] for y, x in cells}) == 1:
        assert sent[r][c] == max(cut[y][x] for y, x in cells)           # the strongest, never less
        return [(r, c, size)]
    assert size > 2, "a cell changed that is not in a merged square"
    half = size // 2
    return [s for y in (r, r + half) for x in (c, c + half) for s in _merged_squares(cut, sent, half, y, x)]


def test_a_real_tile_too_busy_for_a_packet_is_simplified_not_halved():
    """Its tree is 181 bytes, and the packet holds 145."""
    picture, frame = read_picture(STHPL, "RADSTHPL"), FRAMES["RADSTHPL"]
    tile = cut_tile(picture, frame, *BUSY)
    assert len(v5._radar_pack(tile.rows)) > 145
    data, rows = _sent(tile, picture, frame)
    assert len(data) >= v5.MAX_SEND - 3                                 # the packet is used, not half empty
    squares = _merged_squares(tile.rows, rows)
    changed = sum(a != z for old, new in zip(tile.rows, rows) for a, z in zip(old, new))
    assert squares and changed < 100

    def damage(grid):
        return sum(int(tile.pixels[r, c, level]) * abs(grid[r][c] - level)
                   for r in range(32) for c in range(32) for level in range(4))
    coarse = v5.radar_coarsen(tile.rows)
    halved = [[coarse[r // 2][c // 2] for c in range(32)] for r in range(32)]
    assert damage(tile.rows) < damage(rows) < damage(halved)


def test_the_bytes_of_a_simplified_tile_do_not_change():
    """The same picture is the same bytes, on every machine and in every version."""
    picture, frame = read_picture(STHPL, "RADSTHPL"), FRAMES["RADSTHPL"]
    data, _ = _sent(cut_tile(picture, frame, *BUSY), picture, frame)
    assert hashlib.sha256(data[4:]).hexdigest()[:16] == "fc3d7d4b39a86c30"


def test_a_tile_that_fits_is_sent_as_it_was_cut():
    picture, frame = read_picture(STHPL, "RADSTHPL"), FRAMES["RADSTHPL"]
    tile = cut_tile(picture, frame, 32, -98, 0)
    assert _sent(tile, picture, frame)[1] == tile.rows


@pytest.mark.parametrize("cells_bytes", [6, 9, 12, 15, 18])
def test_simplifying_does_the_least_damage_there_is(monkeypatch, cells_bytes):
    """Against every way of merging squares in one busy 8 x 8 corner."""
    import random
    from meshcore_weather.radar import tiles
    rng = random.Random(cells_bytes)
    rows = _rows(32, [(r, c, rng.choice((0, 0, 1, 2, 3))) for r in range(8) for c in range(8)])
    tile = tiles.RadarTile(south=32, west=-98, zoom=0, rows=rows, bounds=None, wet=0)
    monkeypatch.setattr(tiles, "MAX_SEND", 12 + cells_bytes)

    def ways(r, c, size):
        """Every (bits, damage) this square can have; no pixels, so damage is levels added."""
        cells = [rows[y][x] for y in range(r, r + size) for x in range(c, c + size)]
        if size == 1:
            return {(2, 0)}
        found = {(3, sum(max(cells) - v for v in cells))}
        if len(set(cells)) > 1:
            half, sums = size // 2, {(1, 0)}
            for y, x in ((r, c), (r, c + half), (r + half, c), (r + half, c + half)):
                sums = {(p + q, d + e) for p, d in sums for q, e in ways(y, x, half)}
            found |= sums
        return found

    out = simplify(tile)
    assert len(v5._radar_pack(out)) <= cells_bytes < len(v5._radar_pack(rows))
    damage = sum(z - a for old, new in zip(rows, out) for a, z in zip(old, new))
    assert damage == min(d for bits, d in ways(0, 0, 32) if bits <= 8 * cells_bytes)


@pytest.mark.parametrize("bounds", [
    None, (0, 26, 0, 31), (1, 30, 1, 30), (5, 5, 0, 31), (3, 31, 7, 7), (0, 31, 0, 0), (15, 16, 15, 16),
    (1, 31, 0, 30), (0, 30, 3, 31)])
def test_the_busiest_tile_always_fits(bounds):
    picture, frame = read_picture(STHPL, "RADSTHPL"), FRAMES["RADSTHPL"]
    cut = cut_tile(picture, frame, 32, -98, 0)
    for seed in range(3):
        for pixels in (None, cut.pixels):
            tile = _noise(replace(cut, bounds=bounds, pixels=pixels), seed)
            _, rows = _sent(tile, picture, frame)                       # encode_radar refuses echo outside bounds
            r0, r1, c0, c1 = bounds or (0, 31, 0, 31)
            for r, c, size in _merged_squares(tile.rows, rows):
                assert r0 <= r and r + size - 1 <= r1 and c0 <= c and c + size - 1 <= c1


def test_a_tile_with_every_square_merged_fits_inside_any_bounds():
    """The longest tree `simplify` can be left with: only the squares across the edge are split."""
    grid = [[1 if 1 <= r <= 30 and 1 <= c <= 30 else 0 for c in range(32)] for r in range(32)]
    assert len(v5._radar_pack(grid)) == 102 <= v5.MAX_SEND - 16
    for a in range(32):
        for z in range(a, 32):
            rows = [[1 if a <= r <= z and a <= c <= z else 0 for c in range(32)] for r in range(32)]
            assert len(v5._radar_pack(rows)) <= 102


# ---------------------------------------------------------------------------
# The source and the service
# ---------------------------------------------------------------------------


def test_the_newest_picture_is_found_and_decoded_once():
    source = RadarSource(FIXTURES)
    assert source.available
    picture = source.newest("RADSTHPL", NOW)
    assert picture is not None and picture.path == STHPL
    assert source.newest("RADSTHPL", NOW) is picture                    # cached
    assert source.newest("RADGRTLK", NOW) is None
    assert set(source.status(NOW)) == {"RADALLPR", "RADSTHPL"}


def test_a_damaged_newest_file_falls_back_to_the_one_before(tmp_path):
    day = tmp_path / "2026-09-20"
    day.mkdir()
    (day / STHPL.name).write_bytes(STHPL.read_bytes())
    newer = STHPL.name.replace("20260920234644", "20260920235944")
    (day / newer).write_bytes(STHPL.read_bytes()[:2000])
    old = (datetime.now() - timedelta(minutes=5)).timestamp()
    for f in day.iterdir():
        os.utime(f, (old, old))
    picture = RadarSource(tmp_path).newest("RADSTHPL", NOW + timedelta(minutes=15))
    assert picture is not None and picture.path.name == STHPL.name


def test_the_service_answers_and_lets_go_of_old_pictures():
    service = RadarService(FIXTURES)
    tile, picture, frame = service.tile_for(32.78, -96.80, 0, now=NOW)
    assert (tile.south, tile.west, frame.id) == (32, -98, "RADSTHPL")
    tile, picture, frame = service.tile_for(18.22, -66.59, 0, now=NOW)
    assert frame.id == "RADALLPR"
    assert service.tile_for(32.78, -96.80, 0, now=NOW + timedelta(hours=2)) is None
    assert service.tile_for(47.6, -122.3, 0, now=NOW) is None           # no Pacific Northwest picture here
    assert not RadarService(None).available and RadarService(None).tile_for(32, -96) is None


# ---------------------------------------------------------------------------
# `>radar`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("arg, expected", [
    ("", ("", 0, None)),
    ("32.780,-96.800", ("32.780,-96.800", 0, None)),
    ("32.780,-96.800 z2", ("32.780,-96.800", 2, None)),
    ("round rock tx Z1", ("round rock tx", 1, None)),
    ("z3", ("", 3, None)),
    ("zion il", ("zion il", 0, None)),       # a town, not a zoom
    ("austin tx z4", None),
    ("austin tx z-1", ("austin tx", -1, None)),
    ("32.780,-96.800 z-1", ("32.780,-96.800", -1, None)),
    ("30.5,-97.5 z-1 loop 2353 2338", ("30.5,-97.5", -1, [1433, 1418])),
    ("z-1", ("", -1, None)),                 # the bot's home
    ("austin tx z-2", ("austin tx z-2", 0, None)),   # no such zoom: a place that will not resolve
    ("32.780,-96.800 loop", ("32.780,-96.800", 0, [])),
    ("30.270,-97.740 z1 loop 2353 2338", ("30.270,-97.740", 1, [1433, 1418])),
    ("78701 Z1 LOOP 0008", ("78701", 1, [8])),
    ("loop", ("", 0, [])),                   # the bot's home, looped
    ("loop tx", ("loop tx", 0, None)),       # Loop, Texas
    ("austin loop 2599", ("austin", 0, [])), # not a time: matches nothing held
])
def test_parsing_the_request(arg, expected):
    assert b.parse_radar_request(arg) == expected


def test_the_refusal_letter():
    assert b.request_letter("radar") == b.request_letter(">radar") == "x"
    assert b.request_letter("rain") == "r" and b.request_letter("w") == "w" and b.request_letter("") == "?"
    assert v5.decode(b.not_available(1, BOT, "radar", v5.REASON_NO_DATA))["request"] == "x"


def _responder(monkeypatch, root=FIXTURES, now=NOW):
    import meshcore_weather.schedule.scheduler as sched_mod
    from meshcore_weather.parser.weather import WeatherStore
    from meshcore_weather.protocol.broadcaster import AppResponder
    from meshcore_weather.radar import service as service_mod

    monkeypatch.setattr(sched_mod, "TX_SPACING", 0)
    radar = RadarService(root)
    real = radar.tile_for
    monkeypatch.setattr(radar, "tile_for", lambda lat, lon, zoom=0, now_=None: real(lat, lon, zoom, now=now))
    real_loop = radar.loop_for
    monkeypatch.setattr(radar, "loop_for", lambda lat, lon, zoom=0, now_=None: real_loop(lat, lon, zoom, now=now))
    monkeypatch.setattr(service_mod, "_shared", radar)
    radio = MagicMock()
    radio._mc = MagicMock()
    radio._mc.self_info = {"public_key": "1d04" + "00" * 30}
    sent = []

    async def cap(data, data_type=0xFF10, ev=None):
        sent.append(data)
        return True

    radio.send_channel_data = cap
    return AppResponder(WeatherStore(), radio, render_text=lambda c, a: None), sent


async def test_a_radar_request_is_one_packet(monkeypatch):
    responder, sent = _responder(monkeypatch)
    outcome = await responder.handle_request(">radar 32.780,-96.800", "aa")
    assert outcome == "1 packet(s), 132 B"
    out = v5.decode(sent[0])
    assert out["name"] == "radar" and (out["south"], out["west"], out["zoom"]) == (32, -98, 0)
    assert out["taken_min"] == TAKEN_MIN and out["source"] == v5.SOURCE_GOES and out["product"] == 1


async def test_a_request_in_whole_degrees_is_answered_with_that_tile(monkeypatch):
    responder, sent = _responder(monkeypatch)
    await responder.handle_request(">radar 33,-97", "aa")
    out = v5.decode(sent[0])
    assert (out["name"], out["south"], out["west"], out["zoom"]) == ("radar", 32, -98, 0)

    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    await responder.handle_request(">radar 37,-97 loop 0108 0022", "aa")
    out = [v5.decode(x) for x in sent]
    assert [(o["south"], o["west"], o["taken_min"] % 1440) for o in out] == [(36, -98, 58)]


async def test_every_tile_sent_leaves_an_audit_line(monkeypatch, tmp_path):
    """scripts/radar_audit.py scores tiles against their source pictures, and
    this line is how it knows which tiles people actually pulled."""
    target = tmp_path / "radar_audit.jsonl"                                # where the fixture points
    responder, sent = _responder(monkeypatch)
    await responder.handle_request(">radar 32.780,-96.800", "aabbccddeeff00112233")
    await responder.handle_request(">radar 32.9,-97.1", "bb")             # refused: no line
    lines = [json.loads(x) for x in target.read_text().splitlines()]
    assert len(lines) == 1
    line = lines[0]
    assert (line["south"], line["west"], line["zoom"], line["product"]) == (32, -98, 0, "RADSTHPL")
    assert line["file"] == STHPL.name and line["taken_min"] == TAKEN_MIN and line["taken_is_printed"]
    assert line["sender"] == "aabbccddeeff" and line["request"] == ">radar 32.780,-96.800"
    assert bytes.fromhex(line["hex"])[1:] == sent[0][1:] and line["bytes"] == 132
    assert line["received"] == int(received_time(STHPL.name).timestamp())
    assert line["on_disk"] == int(STHPL.stat().st_mtime)
    assert line["simplified"] is False and line["coarse"] is False
    assert not responder._radar_cut


async def test_the_journal_and_the_audit_line_say_a_tile_was_simplified(monkeypatch, tmp_path, caplog):
    responder, sent = _responder(monkeypatch)
    south, west, zoom = BUSY
    with caplog.at_level("INFO"):
        await responder.handle_request(">radar 32.780,-96.800", "aa")
        await responder.handle_request(f">radar {south + 0.5:.3f},{west + 0.5:.3f} z{zoom}", "bb")
    logged = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Radar tile")]
    assert [m.endswith(" B (simplified)") for m in logged] == [False, True]
    lines = [json.loads(x) for x in (tmp_path / "radar_audit.jsonl").read_text().splitlines()]
    assert [x["simplified"] for x in lines] == [False, True]
    assert lines[1]["bytes"] == len(sent[1]) and not lines[1]["coarse"]


def test_the_audit_tells_the_older_scale_from_a_mismatch():
    """The vector is a tile whose 50 to 55 dBZ cells went out as moderate."""
    import importlib.util
    root = Path(__file__).parent.parent
    spec = importlib.util.spec_from_file_location("radar_audit", root / "scripts" / "radar_audit.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    vector = next(v for v in json.loads((root / "docs" / "meshwx_v5_vectors.json").read_text())
                  if v["name"] == "radar_tile")
    picture, frame = read_picture(STHPL, "RADSTHPL"), FRAMES["RADSTHPL"]
    tile = cut_tile(picture, frame, 32, -98, 0)
    old = {"hex": vector["hex"]}
    assert script.reproduced(old, tile) == "older scale"
    assert script.reproduced({**old, "on_disk": None}, tile) is False       # this bot should have sent heavy
    assert script.reproduced({"hex": b.radar_message(1, BOT, tile, picture, frame).hex()}, tile) is True
    wet = next(row for row in tile.rows if 1 in row)
    wet[wet.index(1)] = 0
    assert script.reproduced(old, tile) is False                            # another cell differs too

    # A tile that does not fit: 16 x 16 from an older bot, 32 x 32 with merged squares from this one.
    tile = cut_tile(picture, frame, *BUSY)
    common = dict(taken_min=1, south=tile.south, west=tile.west, zoom=tile.zoom, product=1)
    coarse = v5.radar_coarsen(tile.rows)
    old = {"hex": v5.encode_radar(1, BOT, rows=coarse, **common).hex(), "on_disk": None}
    assert script.reproduced(old, tile) == "older coarse"
    assert script.reproduced({**old, "simplified": False}, tile) is False   # this bot sends no 16 x 16
    older = [[2 if v == 3 else v for v in row] for row in coarse]
    old = {"hex": v5.encode_radar(1, BOT, rows=older, **common).hex()}
    assert script.reproduced(old, tile) == "older scale"
    coarse[0][0] = 3 - coarse[0][0]
    old = {"hex": v5.encode_radar(1, BOT, rows=coarse, **common).hex(), "on_disk": None}
    assert script.reproduced(old, tile) is False
    new = {"hex": b.radar_message(1, BOT, tile, picture, frame).hex(), "on_disk": None}
    assert script.reproduced(new, tile) is True
    assert script.packet_size(tile) == (len(new["hex"]) // 2, True)

    # The older bot's 16 x 16 left out the cells the bounds cut through.
    tile = _noise(cut_tile(picture, frame, 24, -100, 1))
    r0, r1, c0, c1 = coarse_bounds(tile.bounds)
    rows = [[v if r0 <= r <= r1 and c0 <= c <= c1 else 0 for c, v in enumerate(row)]
            for r, row in enumerate(v5.radar_coarsen(tile.rows))]
    old = {"hex": v5.encode_radar(1, BOT, rows=rows, bounds=(r0, r1, c0, c1), **common).hex(), "on_disk": None}
    assert script.reproduced(old, tile) == "older coarse"


def test_the_audit_log_is_cut_and_never_raises(tmp_path):
    from meshcore_weather.radar import audit
    picture = read_picture(STHPL, "RADSTHPL")
    frame = FRAMES["RADSTHPL"]
    tile = cut_tile(picture, frame, 32, -98, 0)
    packet = b.radar_message(1, BOT, tile, picture, frame)
    target = tmp_path / "radar_audit.jsonl"
    target.write_bytes(b"x" * (audit.MAX_BYTES + 1))
    audit.record(request=">radar", sender="s", tile=tile, picture=picture, frame=frame,
                 packet=packet, file=target)
    assert target.with_suffix(".jsonl.1").exists() and len(target.read_text().splitlines()) == 1
    picture.path = tmp_path / "gone.GIF"                                   # aged off the disk meanwhile
    audit.record(request=">radar", sender="s", tile=tile, picture=picture, frame=frame,
                 packet=packet, file=target)
    assert json.loads(target.read_text().splitlines()[1])["on_disk"] is None
    audit.record(request=">radar", sender="s", tile=None, picture=None, frame=None,
                 packet=b"", file=target)                                   # logged, not raised


async def test_the_same_picture_of_the_same_tile_is_refused_for_five_minutes(monkeypatch):
    responder, sent = _responder(monkeypatch)
    await responder.handle_request(">radar 32.780,-96.800", "aa")
    await responder.handle_request(">radar 32.9,-97.1", "bb")          # another phone, the same tile
    refusal = v5.decode(sent[1])
    assert refusal["name"] == "not_available" and refusal["request"] == "x"
    assert refusal["reason"] == v5.REASON_RATE_LIMITED
    assert [c["south"] for c in responder.radar_cooldowns()] == [32]
    await responder.handle_request(">radar 32.780,-96.800 z1", "cc")   # a wider tile is another tile
    assert v5.decode(sent[2])["name"] == "radar" and v5.decode(sent[2])["zoom"] == 1
    responder.clear_radar_cooldowns()
    await responder.handle_request(">radar 32.780,-96.800", "dd")
    assert v5.decode(sent[3])["name"] == "radar"


@pytest.mark.parametrize("text, reason", [
    (">radar 47.600,-122.300", v5.REASON_NO_DATA),                     # no picture of Seattle here
    (">radar 13.450,144.790", v5.REASON_NO_DATA),                      # Guam is not calibrated
    (">radar nowhere at all zz", v5.REASON_UNKNOWN_LOCATION),
    (">radar 32.780,-96.800 z7", v5.REASON_UNKNOWN_LOCATION),
])
async def test_refusals(monkeypatch, text, reason):
    responder, sent = _responder(monkeypatch)
    await responder.handle_request(text, "aa")
    out = v5.decode(sent[0])
    assert (out["name"], out["request"], out["reason"]) == ("not_available", "x", reason)


async def test_a_bot_without_a_dish_says_so(monkeypatch, tmp_path):
    responder, sent = _responder(monkeypatch, root=tmp_path / "nothing-here")
    await responder.handle_request(">radar 32.780,-96.800", "aa")
    assert v5.decode(sent[0])["reason"] == v5.REASON_UNSUPPORTED


async def test_an_old_picture_is_no_answer(monkeypatch):
    responder, sent = _responder(monkeypatch, now=NOW + timedelta(hours=3))
    await responder.handle_request(">radar 32.780,-96.800", "aa")
    assert v5.decode(sent[0])["reason"] == v5.REASON_NO_DATA


# ---------------------------------------------------------------------------
# The words
# ---------------------------------------------------------------------------


def test_the_text_reply():
    from meshcore_weather.core import render_text
    loc = {"name": "Dallas", "state": "TX", "lat": 32.78, "lon": -96.80}
    taken = datetime(2026, 9, 20, 23, 38, tzinfo=timezone.utc)
    text = render_text.radar(loc, taken, {"here": 1, "nearest": (1, 4.0, "W"), "heavy": (3, 41.6, "S")}, now=NOW)
    assert "(11 min old)" in text and "Dallas: light precipitation here. Heavy 42 km S" in text
    text = render_text.radar(loc, taken, {"here": 0, "nearest": (2, 37.3, "N"), "heavy": None}, now=NOW)
    assert text.endswith("dry here. Nearest precipitation 37 km N, moderate")
    text = render_text.radar(loc, taken, {"here": 0, "nearest": None, "heavy": None}, now=NOW)
    assert text.endswith("no precipitation on the picture (220 km across)")
    assert "does not reach" in render_text.radar(loc, taken, {"here": None, "nearest": None, "heavy": None}, now=NOW)
    assert "no recent radar picture" in render_text.radar(loc, taken, None, now=NOW)


async def test_radar_is_a_word_people_can_type():
    from meshcore_weather.nlp import parse_intent
    assert await parse_intent("radar austin tx") == {"command": "radar", "location": "austin tx"}
    assert await parse_intent("radar") == {"command": "radar", "location": ""}


# ---------------------------------------------------------------------------
# Revision 13: the last hour (`loop`)
# ---------------------------------------------------------------------------


def test_the_source_finds_the_hour_before_a_picture():
    source = RadarSource(LOOP_ROOT)
    newest = source.newest("RADSTHPL", LOOP_NOW)
    assert newest.taken.strftime("%H:%M") == "01:08"
    older = source.older("RADSTHPL", newest, 60, LOOP_NOW)
    assert [p.taken.strftime("%H:%M") for p in older] == ["00:58", "00:22"]
    assert source.older("RADSTHPL", newest, 60, LOOP_NOW)[0] is older[0]   # decoded once


def test_a_loop_is_one_product_oldest_first(monkeypatch):
    service = RadarService(LOOP_ROOT)
    frames = service.loop_for(37.0, -97.0, 0, now=LOOP_NOW)
    assert [p.taken.strftime("%H:%M") for _, p, _ in frames] == ["00:22", "00:58", "01:08"]
    assert {(t.south, t.west, t.zoom) for t, _, _ in frames} == {(36, -98, 0)}
    assert {f.id for _, _, f in frames} == {"RADSTHPL"}
    # 00:58 is exactly 10 minutes before 01:08, the closest two steps may be.
    monkeypatch.setattr(v5, "RADAR_LOOP_MIN_SPACING_MIN", 11)
    assert [p.taken.strftime("%H:%M") for _, p, _ in service.loop_for(37.0, -97.0, 0, now=LOOP_NOW)] == [
        "00:22", "01:08"]
    assert service.loop_for(37.0, -97.0, 0, now=LOOP_NOW + timedelta(hours=2)) == []


async def test_a_loop_request_sends_the_hour_oldest_first(monkeypatch):
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    outcome = await responder.handle_request(">radar 37.000,-97.000 loop", "aa")
    assert outcome.startswith("3 packet(s)")
    out = [v5.decode(x) for x in sent]
    assert [o["name"] for o in out] == ["radar"] * 3
    assert [o["taken_min"] % 1440 for o in out] == [22, 58, 68]
    assert len(responder.radar_cooldowns()) == 3                         # every frame starts its window
    # Asked again at once: everything went by in the last five minutes.
    await responder.handle_request(">radar 37.000,-97.000 loop", "bb")
    assert v5.decode(sent[3])["reason"] == v5.REASON_RATE_LIMITED


async def test_a_loop_leaves_out_what_the_app_holds(monkeypatch):
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    await responder.handle_request(">radar 37.000,-97.000 loop 0108 0022", "aa")
    out = [v5.decode(x) for x in sent]
    assert [(o["name"], o["zoom"], o["taken_min"] % 1440) for o in out] == [("radar", 0, 58)]
    responder.clear_radar_cooldowns()
    sent.clear()
    await responder.handle_request(">radar 37.000,-97.000 loop 0108 0058 0022", "bb")
    assert v5.decode(sent[0])["reason"] == v5.REASON_RATE_LIMITED       # nothing it lacks


async def test_a_resend_gets_the_tile_the_phone_lost(monkeypatch):
    responder, sent = _responder(monkeypatch)
    await responder.handle_request(">radar 32.780,-96.800", "aa")
    responder._last_by_sender.clear()
    await responder.handle_request(">radar 32.780,-96.800", "aa", again=True)
    assert v5.decode(sent[1])["name"] == "radar" and sent[1][1:] == sent[0][1:]
    responder._last_by_sender.clear()
    await responder.handle_request(">radar 32.780,-96.800", "aa")      # tapped again: a new request
    assert v5.decode(sent[2])["reason"] == v5.REASON_RATE_LIMITED


async def test_a_resend_does_not_pass_the_hourly_budget(monkeypatch):
    responder, sent = _responder(monkeypatch)
    responder._sent.extend([time.time()] * settings.app_packets_per_hour)
    assert await responder.handle_request(">radar 32.780,-96.800", "aa", again=True) == "hourly budget spent"
    assert sent == []


async def test_only_a_fresh_answer_drops_the_last_ones_resends(monkeypatch):
    from meshcore_weather.protocol import broadcaster as mod
    responder, sent = _responder(monkeypatch)
    dropped = []
    monkeypatch.setattr(mod.delivery_tracker, "supersede", lambda ev: dropped.append(ev) or 0)
    first = {"id": 1}
    await responder.handle_request(">radar 32.780,-96.800", "aa")
    await responder.handle_request(">radar 32.780,-96.800", "bb", earlier=first)     # refused, reason 4
    assert first not in dropped
    await responder.handle_request(">radar 32.780,-96.800", "cc", again=True, earlier=first)
    assert dropped[-1] is first


async def test_a_loop_that_lists_pictures_gets_every_other_one(monkeypatch):
    """A tile that went out minutes ago, scheduled or as an answer, is sent
    to a phone whose list shows it did not arrive."""
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    await responder.handle_request(">radar 37.000,-97.000 loop", "aa")
    sent.clear()
    await responder.handle_request(">radar 37.000,-97.000 loop 0058", "bb")
    assert [v5.decode(x)["taken_min"] % 1440 for x in sent] == [22, 68]
    sent.clear()
    await responder.handle_request(">radar 37.000,-97.000 loop", "cc")   # no list: the window holds
    assert v5.decode(sent[0])["reason"] == v5.REASON_RATE_LIMITED
    sent.clear()
    await responder.handle_request(">radar 37.000,-97.000 loop", "dd", again=True)
    assert [v5.decode(x)["taken_min"] % 1440 for x in sent] == [22, 58, 68]


async def test_a_loop_whose_list_was_cut_short_still_gets_an_older_lost_picture(monkeypatch):
    """A 40-byte request with a coordinate has room for the newest times only,
    so an older lost picture cannot be told from a held one: it is sent."""
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    await responder.handle_request(">radar 37.000,-97.000 loop", "aa")
    sent.clear()
    await responder.handle_request(">radar 37.000,-97.000 loop 0108 0058", "aa2")
    assert [v5.decode(x)["taken_min"] % 1440 for x in sent] == [22]


async def test_a_loop_with_no_picture_says_so(monkeypatch):
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW + timedelta(hours=3))
    await responder.handle_request(">radar 37.000,-97.000 loop", "aa")
    assert v5.decode(sent[0])["reason"] == v5.REASON_NO_DATA


# ---------------------------------------------------------------------------
# The 1 degree tile (type 14, `z-1`)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lat, lon, fine, wide", [
    (30.2672, -97.7431, (30.0, -98.0), (29, -99)),       # Austin
    (32.78, -96.80, (32.5, -97.5), (32, -98)),           # Dallas
    (39.74, -104.99, (39.0, -105.5), (39, -106)),        # Denver
    (21.31, -157.86, (21.0, -158.5), (20, -159)),        # Honolulu
    (18.47, -66.11, (18.0, -66.5), (17, -67)),           # San Juan
    (30.25, -97.75, (30.0, -98.0), (29, -99)),           # a tie goes up
    (30.75, -97.25, (30.5, -97.5), (30, -98)),
    (-0.1, 0.1, (-0.5, -0.5), (-1, -1)),
    (30.5, -97.5, (30.0, -98.0), (30, -98)),             # Austin's fine tile by its middle
])
def test_the_fine_tile_for_a_coordinate(lat, lon, fine, wide):
    assert v5.radar_tile(lat, lon, -1) == fine
    assert v5.radar_tile(lat, lon, 0) == wide


def test_a_fine_tile_lies_inside_the_2_degree_tile_of_the_same_coordinate():
    import random
    rng = random.Random(1)
    assert tile_span(-1) == 1
    for _ in range(10_000):
        lat, lon = rng.uniform(-88, 88), rng.uniform(-178, 178)
        fine, wide = v5.radar_tile(lat, lon, -1), v5.radar_tile(lat, lon, 0)
        for value, edge, outer in zip((lat, lon), fine, wide):
            assert 0.25 <= value - edge <= 0.75
            assert outer <= edge and edge + 1 <= outer + 2


def _fine_ids(lat, lon):
    return [f.id for f in candidates(list(FRAMES.values()), *v5.radar_tile(lat, lon, -1), -1)]


def test_only_a_fine_picture_that_holds_all_of_it_makes_a_fine_tile():
    assert _fine_ids(32.78, -96.80) == ["RADSTHPL", "RADSMSVY"]          # never the national picture
    assert _fine_ids(18.47, -66.11) == ["RADALLPR"]
    assert _fine_ids(61.2, -149.9) == []                                 # Alaska is 12 pixels a degree
    assert _fine_ids(13.45, 144.79) == []                                # Guam is not calibrated
    # The Carolinas at 36 N: an edge of every regional picture runs through the tile.
    assert candidates(list(FRAMES.values()), 35.5, -82.0, -1) == []
    assert "RADREFUS" in [f.id for f in candidates(list(FRAMES.values()), 35, -83, 0)]
    # A whole tile is whole in the grid too, all over the lattice.
    for half_south in range(40, 100):
        for half_west in range(-250, -130):
            south, west = half_south / 2, half_west / 2
            for f in candidates(list(FRAMES.values()), south, west, -1):
                assert f.south <= south + 1e-9 and south + 1 <= f.north + 1e-9
                assert f.west <= west + 1e-9 and west + 1 <= f.east + 1e-9


@pytest.mark.parametrize("name, seq, lat, lon", [
    ("radar_fine_tile", 43, 32.78, -96.80),
    ("radar_fine_austin", 44, 30.2672, -97.7431),
])
def test_the_fine_vectors_are_what_the_bot_cuts(name, seq, lat, lon):
    vector = next(v for v in json.loads(
        (Path(__file__).parent.parent / "docs" / "meshwx_v5_vectors.json").read_text()) if v["name"] == name)
    tile, picture, frame = RadarService(FIXTURES).tile_for(lat, lon, -1, now=NOW)
    assert tile.bounds is None and frame.id == "RADSTHPL"
    assert b.radar_message(seq, BOT, tile, picture, frame).hex() == vector["hex"]


def test_a_fine_tile_too_busy_for_a_packet_is_simplified():
    picture, frame = read_picture(STHPL, "RADSTHPL"), FRAMES["RADSTHPL"]
    tile = _noise(cut_tile(picture, frame, 32.5, -97.5, -1))
    data, rows = _sent(tile, picture, frame)
    assert data[3] >> 4 == v5.TYPE_RADAR_FINE and data[3] & 0x3 == 0
    assert _merged_squares(tile.rows, rows)


def _with_a_hidden_block(where, size, first=10):
    """A tile of steady moderate rain with a square of cells hidden in the picture."""
    frame, (south, west, zoom) = FRAMES["RADSTHPL"], where
    picture = read_picture(STHPL, "RADSTHPL")
    levels = np.full_like(picture.levels, 2)
    cell = tile_span(zoom) / v5.RADAR_GRID
    top, bottom = (frame.y(south + tile_span(zoom) - r * cell) for r in (first, first + size))
    left, right = (frame.x(west + c * cell) for c in (first, first + size))
    levels[int(top):int(bottom) + 1, int(left):int(right) + 1] = -1
    return cut_tile(replace(picture, levels=levels), frame, south, west, zoom)


def test_ground_hidden_by_a_label_is_not_dry_in_a_fine_tile():
    tile = _with_a_hidden_block((32.5, -97.5, -1), size=12)
    assert int((tile.pixels.sum(axis=2) == 0).sum()) >= 12 * 12
    assert tile.rows == [[2] * 32] * 32


def test_how_far_a_type_11_tile_fills_hidden_ground_does_not_change():
    """Four cells from each side: the middle of a wide block stays 0."""
    tile = _with_a_hidden_block((32, -98, 0), size=12)
    hidden = tile.pixels.sum(axis=2) == 0
    deep = [(r, c) for r in range(4, 28) for c in range(4, 28) if hidden[r - 4:r + 5, c - 4:c + 5].all()]
    assert deep and {(r, c) for r in range(32) for c in range(32) if tile.rows[r][c] == 0} == set(deep)


def _shapes(sent):
    return [(d["name"], d.get("south"), d.get("west"), d.get("zoom")) for d in map(v5.decode, sent)]


FINE_DALLAS = ("radar_fine", 32.5, -97.5, -1)
WIDE_DALLAS = ("radar", 32, -98, 0)


async def test_a_fine_request_is_one_type_14_with_its_own_window(monkeypatch):
    responder, sent = _responder(monkeypatch)
    assert await responder.handle_request(">radar 32.780,-96.800 z-1", "aa") == "1 packet(s), 100 B"
    assert _shapes(sent) == [FINE_DALLAS]
    assert [(c["south"], c["west"], c["zoom"]) for c in responder.radar_cooldowns()] == [(32.5, -97.5, -1)]
    await responder.handle_request(">radar 33,-97 z-1", "bb")             # the same tile, by its middle
    assert v5.decode(sent[1])["reason"] == v5.REASON_RATE_LIMITED
    await responder.handle_request(">radar 32.780,-96.800", "cc")         # the 2 degree tile is another tile
    await responder.handle_request(">radar 32.780,-96.800 z-1", "aa2", again=True)
    assert _shapes(sent[2:]) == [WIDE_DALLAS, FINE_DALLAS]


async def test_without_a_fine_picture_the_answer_is_the_2_degree_tile(monkeypatch):
    from meshcore_weather.radar import tiles
    responder, sent = _responder(monkeypatch)
    monkeypatch.setattr(tiles, "FINE_MIN_PX_PER_DEGREE", 1000.0)
    await responder.handle_request(">radar 32.780,-96.800", "aa")
    await responder.handle_request(">radar 32.780,-96.800 z-1", "bb")     # inside that tile's window
    assert v5.decode(sent[1])["reason"] == v5.REASON_RATE_LIMITED
    responder.clear_radar_cooldowns()
    await responder.handle_request(">radar 32.780,-96.800 z-1", "cc")
    assert _shapes([sent[2]]) == [WIDE_DALLAS] and sent[2][1:] == sent[0][1:]
    await responder.handle_request(">radar 32.780,-96.800", "dd")         # and the fallback starts it
    assert v5.decode(sent[3])["reason"] == v5.REASON_RATE_LIMITED


async def test_with_every_regional_picture_too_old_the_national_one_serves(monkeypatch):
    import numpy as np
    responder, sent = _responder(monkeypatch)
    from meshcore_weather.radar import service as service_mod
    regional = read_picture(STHPL, "RADSTHPL")
    old = replace(regional, taken=NOW - timedelta(minutes=61))
    national = FRAMES["RADREFUS"]
    held = {"RADSTHPL": old, "RADSMSVY": old,
            "RADREFUS": replace(regional, levels=np.zeros((national.height, national.width), np.int8))}
    monkeypatch.setattr(service_mod.shared().source, "newest", lambda product, now=None: held.get(product))
    await responder.handle_request(">radar 32.780,-96.800 z-1", "aa")
    assert _shapes(sent) == [WIDE_DALLAS] and v5.decode(sent[0])["product"] == 0
    held.pop("RADREFUS")
    await responder.handle_request(">radar 32.780,-96.800 z-1", "bb")
    assert v5.decode(sent[1])["reason"] == v5.REASON_NO_DATA


async def test_the_last_hour_of_a_fine_tile(monkeypatch):
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    await responder.handle_request(">radar 37,-97 z-1 loop", "aa")
    assert _shapes(sent) == [("radar_fine", 36.5, -97.5, -1)] * 3
    assert [v5.decode(x)["taken_min"] % 1440 for x in sent] == [22, 58, 68]
    sent.clear()
    await responder.handle_request(">radar 37,-97 z-1 loop 0108 0022", "bb")
    assert [v5.decode(x)["taken_min"] % 1440 for x in sent] == [58]


@pytest.mark.parametrize("held", ["", " 0058", " 0108", " 0108 0058 0022"])
async def test_a_loop_that_falls_back_is_one_picture(monkeypatch, held):
    """The list names pictures of the 1 degree tile, so it does not leave out
    the 2 degree one or open its window."""
    from meshcore_weather.radar import tiles
    monkeypatch.setattr(tiles, "FINE_MIN_PX_PER_DEGREE", 1000.0)
    responder, sent = _responder(monkeypatch, root=LOOP_ROOT, now=LOOP_NOW)
    await responder.handle_request(f">radar 37,-97 z-1 loop{held}", "aa")
    assert _shapes(sent) == [("radar", 36, -98, 0)] and v5.decode(sent[0])["taken_min"] % 1440 == 68
    await responder.handle_request(f">radar 37,-97 z-1 loop{held}", "bb")
    assert v5.decode(sent[1])["reason"] == v5.REASON_RATE_LIMITED
    await responder.handle_request(f">radar 37,-97 z-1 loop{held}", "cc", again=True)
    assert _shapes(sent[2:]) == [("radar", 36, -98, 0)]


@pytest.mark.parametrize("text", [">radar 32.780,-96.800 z-1", ">radar 32.780,-96.800 z-1 loop 2338"])
async def test_switched_off_the_bot_answers_as_one_that_does_not_know_it(monkeypatch, text):
    monkeypatch.setattr(settings, "radar_fine", False)
    responder, sent = _responder(monkeypatch)
    await responder.handle_request(text, "aa")
    out = v5.decode(sent[0])
    assert (out["name"], out["request"], out["reason"]) == ("not_available", "x", v5.REASON_UNKNOWN_LOCATION)
    from meshcore_weather.radar import service as service_mod
    assert service_mod.shared().abilities() == 0
    await responder.handle_request(">radar 32.780,-96.800", "bb")         # the others are as they were
    assert _shapes(sent[1:]) == [WIDE_DALLAS]


def _audit_script():
    import importlib.util
    path = Path(__file__).parent.parent / "scripts" / "radar_audit.py"
    spec = importlib.util.spec_from_file_location("radar_audit", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


async def test_the_audit_reads_fine_tiles_from_the_log_and_from_the_file(monkeypatch, tmp_path, caplog):
    responder, sent = _responder(monkeypatch)
    with caplog.at_level("INFO"):
        await responder.handle_request(">radar 30.5,-97.5 z-1", "aa")
        await responder.handle_request(">radar 32.780,-96.800 z-1", "bb")
        await responder.handle_request(">radar 32.780,-96.800", "cc")
    logged = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Radar tile")]
    assert [m.split(" from")[0] for m in logged] == [
        "Radar tile 30,-98 z-1", "Radar tile 32.5,-97.5 z-1", "Radar tile 32,-98 z0"]
    audit_file = (tmp_path / "radar_audit.jsonl").read_text()
    lines = [json.loads(x) for x in audit_file.splitlines()]
    assert [(x["south"], x["west"], x["zoom"]) for x in lines] == [(30, -98, -1), (32.5, -97.5, -1), (32, -98, 0)]

    # The journal gives a time to the second and no date for the picture.
    stamps = [datetime.fromtimestamp(x["ts"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000") for x in lines]
    journal = "\n".join(f"{at} pi python[1]: INFO x: {m}" for at, m in zip(stamps, logged))
    script = _audit_script()

    def collected(name, audit, log):
        def ssh(command, **kw):
            return audit if command.startswith("cat ") else log if command.startswith("journalctl") else ""
        monkeypatch.setattr(script, "ssh", ssh)
        script.collect(tmp_path / name, hours=26)
        return script.load_jsonl(tmp_path / name / "corpus" / "pulls.jsonl")

    from_file, from_log = collected("file", audit_file, ""), collected("log", "", journal)
    assert [x["source"] for x in from_file + from_log] == ["audit"] * 3 + ["journal"] * 3

    def keys(pulls):
        return [(x["ts"], x["south"], x["west"], x["zoom"]) for x in pulls]
    assert keys(from_file) == keys(from_log)
    assert [type(x["south"]) for x in from_log] == [int, float, int]
    assert [x["source"] for x in collected("both", audit_file, journal)] == ["audit"] * 3    # each send once


def test_the_audit_report_keeps_the_fine_tiles_apart(monkeypatch, tmp_path):
    from meshcore_weather.radar import audit
    script, frame = _audit_script(), FRAMES["RADSTHPL"]
    picture = read_picture(STHPL, "RADSTHPL")
    day = tmp_path / "corpus" / "gifs" / "2026-09-20"
    day.mkdir(parents=True)
    (day / STHPL.name).write_bytes(STHPL.read_bytes())
    pulls = tmp_path / "corpus" / "pulls.jsonl"

    def pull(*where):
        tile = cut_tile(picture, frame, *where)
        audit.record(request=">radar", sender="s", tile=tile, picture=picture, frame=frame,
                     packet=b.radar_message(1, BOT, tile, picture, frame), file=pulls)
        return script.packet_size(tile)

    pull(32, -98, 0)
    plain = (script.evaluate(tmp_path, hours=10**5, sample=1) / "REPORT.md").read_text()
    assert "1 degree tiles" not in plain
    assert pull(32.5, -97.5, -1) == (100, False)
    out = script.evaluate(tmp_path, hours=10**5, sample=1)
    text = (out / "REPORT.md").read_text()

    def table(report, title):
        return report.split(title)[1].split("\n\n")[1].splitlines()
    assert table(text, "## Fidelity") == table(plain, "## Fidelity")       # the daily figures stay comparable
    fine = table(text, "## 1 degree tiles")
    assert fine[0] == table(text, "## Fidelity")[0] and len(fine) == 5 and fine[2].startswith("| light and up |")
    results = json.loads((out / "report.json").read_text())["results"]
    assert [r["reproduced"] for r in results if r["kind"] == "pull"] == [True, True]
    assert all(r["tile"][2] >= 0 for r in results if r["kind"] == "sample")
