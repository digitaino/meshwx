"""Packed text (docs/MeshWX_v5_Spec.md 8.1): the codec, the table file, who
gets it, and its missing packets."""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from meshcore_weather.protocol import broadcaster as bc
from meshcore_weather.protocol import v5
from meshcore_weather.protocol import v5_builders as b

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "meshcore_weather" / "client_data"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
BOT = 0x4C7A
ROOM = v5.MAX_PACKED_BYTES * 8
TAG = v5.RequestTag(0xBBAA, 0x20)


@pytest.fixture(scope="module")
def table():
    return v5.text_table(1)


def _norm(text):
    return " ".join(text.split())


def _product_texts():
    """Pieces of the real products in tests/fixtures, as a reply would carry them."""
    texts = []
    for path in sorted((FIXTURES / "products").glob("*")) + sorted(FIXTURES.glob("*.txt")):
        if path.suffix.lower() != ".txt":
            continue
        raw = path.read_bytes().decode("utf-8", "replace").replace("\r", "")
        texts += [t for t in map(_norm, re.split(r"\n\s*\n", raw)) if t]
        texts.append(_norm(raw)[:9000])
    return texts


def _long_text(sentences=120):
    return " ".join(f"Showers and thunderstorms will move across county {i} this afternoon." for i in range(sentences))


def _packed(text, tag=TAG, **kw):
    return b.text_messages(b.SeqCounter(10), BOT, v5.SUBJECT_AFD, text, packed=tag, **kw)


# -- The codec ----------------------------------------------------------------------


def test_real_texts_come_back_whole_or_cut_at_a_sentence(table):
    texts = _product_texts()
    assert len(texts) > 2000
    for text in texts:
        msgs = _packed(text)
        out = [v5.decode(m) for m in msgs]
        got = "".join(d["text"] for d in out)
        assert 1 <= len(msgs) <= v5.MAX_PACKED_CHUNKS and all(len(m) <= v5.MAX_SEND for m in msgs)
        assert [d["idx"] for d in out] == list(range(len(msgs)))
        if out[0]["cut"]:
            assert text.startswith(got) and got != text and text[len(got)] == " "
        else:
            assert got == text


def test_random_text_with_any_character_comes_back(table):
    rng = random.Random(13)
    alphabet = [chr(c) for c in range(32, 127)] + list("°éʻ‘—☃🌪\n\x00\x7f\ufffd")
    for _ in range(300):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 200)))
        bodies = v5.TextParse(table, text, ROOM * 4).bodies(len(text))
        assert bodies is not None and "".join(table.decode(x) for x in bodies) == text


def test_every_chunk_starts_and_ends_between_tokens_and_characters(table):
    """Escaped characters pushed over the chunk edge one byte at a time: a
    chunk that split one would not be UTF-8 on its own."""
    for lead in range(40):
        text = "x" * lead + "☃🌪é" * 60
        bodies = v5.TextParse(table, text, 1 << 30).bodies(len(text), max_chunks=99)
        assert len(bodies) > 1 and "".join(table.decode(x) for x in bodies) == text


def test_the_split_is_the_cheapest_one():
    """Against every split of a short text, tried one by one."""
    table = v5.text_table(1)
    costs = {t: n for t, n in zip(table.tokens, table.bits) if t}

    def best(text):
        if not text:
            return 0
        return min(costs[text[:n]] + best(text[n:]) for n in range(1, len(text) + 1) if text[:n] in costs)

    for text in ("the rain", "in the 60s", "VRB05KT", "Low temp"):
        assert v5.TextParse(table, text, 1 << 30).cost[len(text)] == best(text)


def test_stopping_early_changes_nothing(table):
    text = _long_text()
    whole = v5.TextParse(table, text, 1 << 30)
    short = v5.TextParse(table, text, ROOM * 4)
    assert whole.reach == len(text) and short.reach < len(text)
    assert short.cost[:short.reach + 1] == whole.cost[:short.reach + 1]
    # Nothing past where it stopped would have fitted.
    assert min(whole.cost[short.reach:]) > ROOM * 4


def test_a_long_reply_is_cut_like_a_text_and_holds_more(table):
    text = _long_text()
    packed = [v5.decode(m) for m in _packed(text, source=v5.SOURCE_GOES)]
    plain = [v5.decode(m) for m in b.text_messages(b.SeqCounter(10), BOT, v5.SUBJECT_AFD, text)]
    got, today = ("".join(d["text"] for d in out) for out in (packed, plain))
    assert len(packed) == v5.MAX_PACKED_CHUNKS and all(d["cut"] and d["source"] == 1 for d in packed)
    assert got.endswith("afternoon.") and got.startswith(today) and len(got) > 1.5 * len(today)
    # The next sentence would not have fitted.
    end = text.index(".", len(got)) + 1
    assert v5.TextParse(table, text, ROOM * 9).bodies(end) is None


def test_a_reply_without_a_sentence_or_a_word_to_stop_at():
    words = _packed("Zq7x" * 3 + " " + "Kj9 " * 900)
    text = "".join(v5.decode(m)["text"] for m in words)
    assert v5.decode(words[0])["cut"] and text.endswith("Kj9")
    one = _packed("☃" * 900)
    assert len(one) == 4 and set("".join(v5.decode(m)["text"] for m in one)) == {"☃"}


def test_the_fields_of_a_chunk():
    msgs = _packed(_long_text(), source=v5.SOURCE_INTERNET)
    m = msgs[1]
    assert m[3] == 0xD0 | 0x8 | 0x1                       # packed text, source 2, cut
    assert list(m[4:9]) == [v5.SUBJECT_AFD, 10, 1, 4, 1]  # subject, group, idx, total, table
    assert m[9:12] == b"\xaa\xbb\x20"                     # the key's first two bytes, ts's low one
    assert v5.request_tag("aabbccddeeff", 0x6A00_0020) == TAG
    d = v5.decode(m)
    assert (d["name"], d["table"], d["asker"], d["ask"]) == ("packed_text", 1, 0xBBAA, 0x20)
    with pytest.raises(ValueError):
        v5.encode_packed_text(0, BOT, subject=0, group=0, idx=0, total=5, table=1, body=b"")
    with pytest.raises(ValueError):
        v5.encode_packed_text(0, BOT, subject=0, group=0, idx=0, total=1, table=1, body=bytes(146))


def test_a_damaged_chunk_is_refused_or_read_never_worse():
    rng = random.Random(7)
    whole = [m for t in _product_texts()[::40] for m in _packed(t)] + _packed("Ewa ☃ é 72°F")
    for m in whole:
        for n in range(len(m)):
            _harmless(m[:n])
        for _ in range(40):
            broken = bytearray(m)
            for _ in range(rng.randrange(1, 4)):
                broken[rng.randrange(4, len(m))] ^= 1 << rng.randrange(8)
            _harmless(bytes(broken))
    for _ in range(2000):
        _harmless(b"\x01\x02\x03\xd0" + bytes(rng.randrange(256) for _ in range(rng.randrange(162))))


def _harmless(data):
    try:
        out = v5.decode(data)
    except ValueError:
        return
    assert out["text"] is None or len(out["text"]) <= len(data) * 8 * v5.MAX_TOKEN_BYTES


def test_an_escape_cut_short_is_refused(table):
    esc, width = table._codes[table.escape], table.bits[table.escape]
    body = (esc << (16 - width)).to_bytes(2, "big") if width <= 16 else b""
    with pytest.raises(ValueError):
        table.decode(body)


def test_a_table_this_bundle_lacks_leaves_the_text_unread():
    m = bytearray(_packed("Rain.")[0])
    m[8] = 200
    d = v5.decode(bytes(m))
    assert d["table"] == 200 and d["text"] is None and d["asker"] == TAG.asker


def test_the_worked_example_of_the_spec():
    """Section 8.1's six-symbol table, too small for TextTable itself."""
    bits, tokens = [2, 2, 3, 3, 3, 3], [" ", "rain", "ESC", "S", "now", "PAD"]
    code, prev, codes = 0, bits[0], {}
    for width, token in zip(bits, tokens):
        code <<= width - prev
        prev = width
        codes[token] = format(code, f"0{width}b")
        code += 1
    assert codes == {" ": "00", "rain": "01", "ESC": "100", "S": "101", "now": "110", "PAD": "111"}

    def pack(*parts):
        s = "".join(codes.get(p, p) for p in parts)
        s += "1" * (-len(s) % 8)
        return int(s, 2).to_bytes(len(s) // 8, "big").hex()

    assert pack("S", "now", " ", "rain") == "b87f"
    assert pack("ESC", "11000010", "ESC", "10110000") == "9852c3"
    spec = (ROOT / "docs" / "MeshWX_v5_Spec.md").read_text()
    assert "`B8 7F`" in spec and "`98 52 C3`" in spec


# -- The table file -----------------------------------------------------------------


def test_every_table_is_the_file_protocol_json_names():
    listed = json.loads((DATA / "protocol.json").read_text())["v5"]["packed_text"]["tables"]
    assert {t["file"] for t in listed} == {p.name for p in DATA.glob("text_table_*.json")}
    for entry in listed:
        data = (DATA / entry["file"]).read_bytes()
        table = v5.TextTable.from_json(data)
        assert entry["file"] == f"text_table_{entry['table']}.json" and table.number == entry["table"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], "a shipped table is never changed"
        assert (len(data), len(table.tokens)) == (entry["bytes"], entry["symbols"])


def test_table_1_is_what_the_spec_says(table):
    assert table.bits == sorted(table.bits) and table.bits[-1] <= 16
    assert table._codes[table.pad] == (1 << table.bits[table.pad]) - 1
    assert sum(1 << (16 - n) for n in table.bits) == 1 << 16
    assert sum(len(t) > 1 for t in table.tokens) == 4096 and len(table.tokens) == 4096 + 95 + 2
    dated = re.compile(r"20\d\d|\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* +\d", re.I)
    assert not [t for t in table.tokens if dated.search(t)]


@pytest.mark.parametrize("change", [
    lambda d: d.update(escape=len(d["tokens"])),
    lambda d: d.update(pad=3),
    lambda d: d["bits"].reverse(),
    lambda d: d["bits"].pop(),
    lambda d: d["bits"].__setitem__(-1, 17),
    lambda d: d["tokens"].__setitem__(5, d["tokens"][6]),
    lambda d: d["tokens"].__setitem__(-2, "x" * 25),
    lambda d: d["tokens"].__setitem__(-2, "é"),
    lambda d: d.pop("tokens"),
])
def test_a_table_file_that_is_not_right_is_refused(change):
    doc = json.loads((DATA / "text_table_1.json").read_text())
    change(doc)
    with pytest.raises(ValueError):
        v5.TextTable.from_json(json.dumps(doc).encode())


def test_a_bot_without_the_right_table_answers_with_text(monkeypatch, tmp_path):
    for name in ("protocol.json", "text_table_1.json"):
        (tmp_path / name).write_bytes((DATA / name).read_bytes())
    monkeypatch.setattr(b, "_CLIENT_DATA", tmp_path)
    try:
        b.packed_table.cache_clear()
        assert _packed("Rain.")[0][3] >> 4 == v5.TYPE_PACKED_TEXT
        (tmp_path / "text_table_1.json").write_bytes(b"{}")
        b.packed_table.cache_clear()
        assert v5.decode(_packed("Rain.")[0])["name"] == "text"
        (tmp_path / "text_table_1.json").unlink()
        b.packed_table.cache_clear()
        assert v5.decode(_packed("Rain.")[0])["name"] == "text"
    finally:
        b.packed_table.cache_clear()


BUILD = """
import sys, json
sys.path.insert(0, {scripts!r})
import build_text_table as t
if __name__ == "__main__":
    texts = json.load(open({texts!r}))
    rows = [(f"2026-{{1 + i % 12:02d}}-05", "warning", f"W{{i % 9}}", x) for i, x in enumerate(texts)]
    sys.stdout.buffer.write(t.table_file(7, t.fit(t.training_rows(rows), 128)))
"""


def test_the_builder_gives_the_same_bytes_twice(tmp_path):
    texts = tmp_path / "texts.json"
    texts.write_text(json.dumps(_product_texts()[:700]))
    script = tmp_path / "build.py"
    script.write_text(BUILD.format(scripts=str(ROOT / "scripts"), texts=str(texts)))
    made = [subprocess.run([sys.executable, str(script)], check=True, capture_output=True,
                           env=os.environ | {"PYTHONHASHSEED": seed, "PYTHONPATH": str(ROOT)}).stdout
            for seed in ("1", "2")]
    assert made[0] == made[1]
    table = v5.TextTable.from_json(made[0])
    assert table.number == 7 and 95 + 2 < len(table.tokens) <= 128 + 95 + 2


# -- Who gets it --------------------------------------------------------------------


def test_the_request_flag():
    plain = v5.encode_request(1, BOT, "aabbccddeeff", 0x6A000020, ">afd EWX")
    asks = v5.encode_request(1, BOT, "aabbccddeeff", 0x6A000020, ">afd EWX", reads_packed=True)
    assert plain[3] == 0x90 and asks[3] == 0x91 and plain[4:] == asks[4:]
    assert not v5.decode_request(plain).reads_packed
    r = v5.decode_request(asks)
    assert r.reads_packed and r.tag == TAG
    # Bits this bot does not know are nobody's business.
    odd = asks[:3] + b"\x9e" + asks[4:]
    assert not v5.decode_request(odd).reads_packed


AFD = "\r\r\n".join(["FXUS64 KEWX 241200", "AFDEWX", "", ".SHORT TERM...", _long_text(), "$$"])


def _responder(monkeypatch, sent):
    import meshcore_weather.schedule.scheduler as sched_mod
    from meshcore_weather.parser.weather import WeatherStore
    monkeypatch.setattr(sched_mod, "TX_SPACING", 0)
    radio = MagicMock()
    radio._mc = MagicMock()
    radio._mc.self_info = {"public_key": "1d04" + "00" * 30}

    async def cap(data, data_type=0xFF10, ev=None):
        sent.append(data)
        return True

    radio.send_channel_data = cap
    store = WeatherStore()
    store._products = {"x": SimpleNamespace(product_type="AFD", office="EWX", timestamp=1, raw_text=AFD, source="sdr")}
    return bc.AppResponder(store, radio, render_text=lambda c, a: f"Words about {c} in {a or 'space'}.")


async def test_every_narrative_answer_comes_in_the_form_asked_for(monkeypatch):
    sent = []
    r = _responder(monkeypatch, sent)
    for i, text in enumerate((">afd EWX", ">storm TX", ">rain TX", ">space", ">sat")):
        sent.clear()
        await r.handle_request(text, f"plain{i}")
        plain = [v5.decode(m) for m in sent]
        sent.clear()
        await r.handle_request(text, f"packed{i}", packed=TAG)
        packed = [v5.decode(m) for m in sent]
        assert {d["name"] for d in plain} == {"text"} and {d["name"] for d in packed} == {"packed_text"}
        assert {(d["asker"], d["ask"]) for d in packed} == {TAG}
        assert {(d["subject"], d["source"]) for d in plain} == {(d["subject"], d["source"]) for d in packed}
        assert "".join(d["text"] for d in packed).startswith("".join(d["text"] for d in plain))
    # What is not a narrative does not change.
    for text in (">afd XYZ", ">cov", ">d"):
        sent.clear()
        await r.handle_request(text, "p" + text, packed=TAG)
        assert sent and all(m[3] >> 4 not in (v5.TYPE_TEXT, v5.TYPE_PACKED_TEXT) for m in sent)


async def test_every_builder_call_passes_the_tag_on(monkeypatch):
    """`>wt`, `>hwo`, `>metar` and `>taf` need products; what matters here is
    that none of them forgets who asked."""
    from meshcore_weather.core import render_text, services
    sent = []
    r = _responder(monkeypatch, sent)
    b.tables.load()
    warning = {"event_code": b.tables.event_code("SV.W"), "vtec_office": "EWX", "vtec_etn": 42,
               "vtec_phenomenon": "SV", "vtec_significance": "W", "headline": "Severe Thunderstorm Warning",
               "description": "Until 145 AM."}
    monkeypatch.setattr(bc, "extract_active_warnings", lambda store, coverage=None: [warning])
    monkeypatch.setattr(services, "outlook_for", lambda store, loc: SimpleNamespace(
        summary_text=lambda: "Today: none.", product=r.store._products["x"]))
    monkeypatch.setattr(services, "station_taf", lambda store, icao: f"TAF {icao} 241130Z P6SM SKC")
    monkeypatch.setattr(services, "raw_metar_for", lambda store, loc: ("KAUS", 0.0, "x"))
    monkeypatch.setattr(services, "taf_for", lambda store, loc: None)
    monkeypatch.setattr(render_text, "raw_metar", lambda loc, found: "METAR KAUS 241151Z CLR")
    for i, text in enumerate((">wt SV.W.EWX.42", ">hwo austin tx", ">taf KAUS", ">metar austin tx")):
        for packed, name in ((None, "text"), (TAG, "packed_text")):
            sent.clear()
            await r.handle_request(text, f"{name}{i}", packed=packed)
            assert [v5.decode(m)["name"] for m in sent] == [name], text


async def test_a_missing_packet_of_a_packed_answer_comes_again(monkeypatch):
    sent = []
    r = _responder(monkeypatch, sent)
    r.scheduler._next_seq = 212
    await r.handle_request(">afd EWX", "a", packed=TAG)
    first = list(sent)
    assert len(first) == 4 and {m[5] for m in first} == {212}       # the group is the first packet's seq
    assert [m[0] for m in first] == [212, 213, 214, 215]
    sent.clear()
    assert (await r.handle_request(">part 212 1,3", "b")).startswith("2 packet(s)")
    assert [m[1:] for m in sent] == [first[1][1:], first[3][1:]] and [m[0] for m in sent] == [216, 217]
    assert await r.handle_request(">part 212 1", "c") == "already resent"
    sent.clear()
    await r.handle_request(">part 212 7", "d")
    assert v5.decode(sent[0])["request"] == "p"


# -- From the datagram to the answer ------------------------------------------------


from tests.test_request_datagram import PHONE, TS, ask, bot, datagram  # noqa: E402,F401


async def test_only_a_request_datagram_with_the_flag_is_answered_packed(bot):  # noqa: F811
    await ask(bot, ">afd EWX", reads_packed=True)
    await ask(bot, ">hwo", ts=TS + 1)
    await bot._handle_dm(PHONE, "Phone", ">storm TX", sender_ts=TS + 2)
    await bot._handle_app_request(">rain TX", "Phone", "ch:Phone", "channel", 1)
    assert [c[0] for c in bot._broadcaster.calls] == [">afd EWX", ">hwo", ">storm TX", ">rain TX"]
    assert bot._broadcaster.packed == [v5.request_tag(PHONE, TS), None, None, None]


async def test_a_copy_is_answered_in_its_own_form(bot):  # noqa: F811
    await ask(bot, ">afd EWX", reads_packed=True)
    bot._clock.t += 10
    await ask(bot, ">afd EWX", reads_packed=True, seq=2)            # the app's resend
    bot._clock.t += 10
    await ask(bot, ">afd EWX", reads_packed=True, seq=3, ts=TS + 20)
    bot._clock.t += 13
    await bot._handle_dm(PHONE, "Phone", ">afd EWX", sender_ts=TS)  # the same phone, by DM
    assert bot._broadcaster.packed == [v5.request_tag(PHONE, TS)] * 2 + [v5.request_tag(PHONE, TS + 20), None]


async def test_asking_again_without_the_flag_is_answered_at_once(bot):  # noqa: F811
    """An app that lacks the table asks once more for Text: a new request,
    not a copy of the one just answered."""
    await ask(bot, ">afd EWX", reads_packed=True)
    bot._clock.t += 3
    await ask(bot, ">afd EWX", ts=TS + 3, seq=2)
    assert bot._broadcaster.packed == [v5.request_tag(PHONE, TS), None]
    bot._clock.t += 3
    await ask(bot, ">afd EWX", ts=TS + 3, seq=3)                    # and that one has copies of its own
    assert len(bot._broadcaster.calls) == 2


async def test_a_copy_that_gets_nothing_leaves_the_first_tag(bot):  # noqa: F811
    """A person taps again under a new ts: the one answer has the first ts, so
    an app matches the tags of its earlier requests as well (spec 19.3)."""
    await ask(bot, ">afd EWX", reads_packed=True)
    bot._clock.t += 5
    await ask(bot, ">afd EWX", reads_packed=True, ts=TS + 5, seq=2)
    assert bot._broadcaster.packed == [v5.request_tag(PHONE, TS)]


async def test_without_the_flag_after_a_packed_copy_is_answered_at_once(bot):  # noqa: F811
    """The record of the Text request takes the form its copy was answered in."""
    tag = v5.request_tag
    await ask(bot, ">afd EWX", reads_packed=True)
    bot._clock.t += 5
    await ask(bot, ">afd EWX", ts=TS + 5, seq=2)
    bot._clock.t += 10
    await ask(bot, ">afd EWX", reads_packed=True, ts=TS + 15, seq=3)
    bot._clock.t += 5
    await ask(bot, ">afd EWX", ts=TS + 20, seq=4)
    assert bot._broadcaster.packed == [tag(PHONE, TS), None, tag(PHONE, TS + 15), None]


async def test_a_silent_packed_copy_does_not_make_the_text_answer_packed(bot):  # noqa: F811
    await ask(bot, ">afd EWX")
    bot._clock.t += 2
    await ask(bot, ">afd EWX", reads_packed=True, ts=TS + 2, seq=2)     # too quick: gets nothing
    bot._clock.t += 2
    await ask(bot, ">afd EWX", ts=TS + 4, seq=3)                        # still a copy of the first
    assert bot._broadcaster.packed == [None]


def test_datagram_helper_sets_the_flag():
    assert datagram(reads_packed=True)[3] == 0x91
