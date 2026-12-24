"""The send path after the 1 October review of the bot's resends.

That day 60 datagrams of 161-165 bytes had no echo at all (the companion
node never reports a repeater's copy of them), 11 resends went out for
packets the mesh had already carried and 22 for packets nobody ever heard,
the hourly resend budget ran out on them, a multi-packet answer's row showed
one packet's result, resends went out between the packets of a batch with
no spacing, and the bot logged resends while its USB link was down.
"""

import asyncio
import time

import pytest
from meshcore import EventType

from meshcore_weather.config import settings
from meshcore_weather.main import channel_fit, reply_not_before
from meshcore_weather.meshcore import delivery, health
from meshcore_weather.meshcore import radio as radio_mod
from meshcore_weather.meshcore.delivery import (
    DeliveryTracker, Outbound, batch_summary, build_channel_data_payload, build_channel_payload,
    echo_visible, max_reported_raw, packet_hash,
)
from meshcore_weather.meshcore.radio import MeshcoreRadio

SECRET = bytes(range(16))


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(settings, "retransmit_max", 1)
    monkeypatch.setattr(settings, "retransmit_per_hour", 30)
    monkeypatch.setattr(settings, "mesh_quiet_s", 600)
    monkeypatch.setattr(settings, "tx_enabled", True)
    monkeypatch.setattr(settings, "scope_url", "")
    monkeypatch.setattr(delivery.random, "uniform", lambda a, b: 0.0)
    return DeliveryTracker()


def _ob(sends, h="ab" * 8, result=True, **kw):
    async def resend(attempt):
        sends.append(attempt)
        return result
    kw.setdefault("window_s", 0.05)
    return Outbound(kind="channel_data", hash=h, resend=resend, **kw)


def _echo(payload: bytes) -> bytes:
    return bytes([0x19, 0x41, 0xAB, 0xBA]) + payload        # FLOOD GRP_DATA, one hop at two bytes


# -- what the node can report ----------------------------------------------------------


def test_a_datagram_of_157_bytes_can_be_echoed_and_one_of_158_cannot():
    for n, seen in ((6, True), (157, True), (158, False), (165, False)):
        payload = build_channel_data_payload(SECRET, 0xFF10, bytes(n))
        assert echo_visible(len(payload)) is seen, n
        assert echo_visible(len(payload), 3) is seen, n             # three-byte hashes too
        assert echo_visible(len(payload), max_raw=max_reported_raw("v1.17.1")) is seen, n
    assert len(build_channel_data_payload(SECRET, 0xFF10, bytes(157))) == 163
    assert len(build_channel_data_payload(SECRET, 0xFF10, bytes(158))) == 179


def test_a_region_scope_costs_the_echo_four_bytes():
    """167 raw bytes come back as 171: over a 172-byte frame less three, and
    inside the 176 bytes of firmware v1.16.0."""
    payload = len(build_channel_data_payload(SECRET, 0xFF10, bytes(157)))
    assert not echo_visible(payload, scoped=True)
    assert echo_visible(payload, scoped=True, max_raw=max_reported_raw("v1.16.0"))
    assert not echo_visible(payload + 16, max_raw=max_reported_raw("v1.16.0"))


@pytest.mark.parametrize("ver, raw", [
    ("v1.16.0", 173), ("v1.17.1-abc1234", 173), ("1.16", 173), ("v2.0.0", 173),
    ("v1.15.0", 169), ("v1.9.1", 169), ("homebrew", 169), ("", 169), (None, 169),
])
def test_the_frame_is_read_off_the_firmware_version(ver, raw):
    assert max_reported_raw(ver) == raw


def test_the_node_scope_is_read_off_our_own_echoes(fast, monkeypatch):
    payload = build_channel_data_payload(SECRET, 0xFF10, bytes(157))
    r = MeshcoreRadio()
    monkeypatch.setattr(radio_mod, "delivery_tracker", fast)
    assert r._can_echo(payload) and r._can_echo(None)
    scoped = bytes([0x18, 1, 2, 3, 4, 0x41, 0xAB, 0xBA])              # TRANSPORT_FLOOD GRP_DATA
    fast.on_rx_log(scoped + payload)
    assert not fast.scoped                                             # somebody else's packet says nothing

    async def go():
        ob = _ob([], h=packet_hash(6, payload))
        task = fast.track(ob)
        fast.on_rx_log(scoped + payload)
        await task
    asyncio.run(go())
    assert fast.scoped and not r._can_echo(payload)
    r.device = {"ver": "v1.17.1"}
    assert r._can_echo(payload)


def test_a_channel_message_within_the_text_budget_can_be_echoed():
    """153 - len(name) bytes of text: 147 for WX-AUS. One byte more is a
    block more of ciphertext, and the node never reports the echo."""
    assert echo_visible(len(build_channel_payload(SECRET, "WX-AUS", "x" * 147, 1)))
    assert not echo_visible(len(build_channel_payload(SECRET, "WX-AUS", "x" * 148, 1)))


def test_no_echo_possible_and_no_corescope_means_no_blind_resend(fast):
    sends = []
    ob = _ob(sends, echo_visible=False)
    asyncio.run(_run(fast, ob))
    assert sends == [] and ob.skipped == "too long for the node to report an echo"


async def _run(tracker, ob):
    await tracker.track(ob)


# -- resends that never happened are not counted ---------------------------------------


def test_a_resend_the_radio_could_not_send_is_not_a_resend(fast):
    """12:27 to 12:32 on 1 October the radio fell off USB four times and the
    log showed resends that never went out."""
    sends = []
    ob = _ob(sends, result=False)
    asyncio.run(_run(fast, ob))
    d = fast.outcome(ob)
    assert sends == [1] and d["resent"] == 0 and d["attempts"] == 1 and ob.skipped == "radio unavailable"
    assert len(fast._resends) == 0                                   # the hourly budget is untouched


def test_a_packet_heard_while_its_resend_waited_its_turn_stays_home(fast):
    sends, payload = [], b"\x51\x00\x00" + bytes(16)
    h = packet_hash(6, payload)

    async def resend(attempt):                     # the echo arrives while it waits at the radio
        fast.on_rx_log(_echo(payload))
        assert fast.heard(h)
        sends.append(attempt)
        return None

    ob = Outbound(kind="channel_data", hash=h, resend=resend, window_s=0.05)
    asyncio.run(_run(fast, ob))
    d = fast.outcome(ob)
    assert d["result"] == "echoed" and d["resent"] == 0 and len(fast._resends) == 0


def test_the_echo_is_timed_from_when_the_resend_went_on_air(fast):
    """The resend can wait seconds for its turn; timing from when it was
    asked for made the echo look quicker, or negative."""
    sends, payload = [], b"\x52\x00\x00" + bytes(16)
    h = packet_hash(6, payload)

    async def resend(attempt):
        await asyncio.sleep(0.1)                   # its turn on the air
        fast.on_tx(h)
        sends.append(time.time())
        return True

    ob = Outbound(kind="channel_data", hash=h, resend=resend, window_s=0.05)

    async def go():
        task = fast.track(ob)
        while not sends:
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.03)
        fast.on_rx_log(_echo(payload))
        await task

    asyncio.run(go())
    d = fast.outcome(ob)
    assert d["echo"] and d["resent"] == 1 and 0 <= d["echo_ms"] < 80


# -- late echoes -------------------------------------------------------------------------


def test_an_echo_after_the_wait_still_counts_and_says_it_was_late(fast, monkeypatch):
    monkeypatch.setattr(settings, "retransmit_max", 0)
    payload = b"\x53\x00\x00" + bytes(16)
    ev = {"delivery": None}
    ob = _ob([], packet_hash(6, payload), ev=ev)

    async def go():
        await fast.track(ob)
        assert ev["delivery"]["result"] == "no_echo"
        fast.on_rx_log(_echo(payload))                # 9 s later, say

    asyncio.run(go())
    assert ev["delivery"]["result"] == "echoed" and ev["delivery"]["late"] is True
    row = fast.recent_outcomes()[-1]
    assert row[2] is True and row[6] == {"late": True}
    assert health.unheard_streak([row]) == 0


# -- CoreScope ---------------------------------------------------------------------------


def test_one_observer_of_a_repeat_is_enough_and_counts_as_heard(fast, monkeypatch):
    monkeypatch.setattr(settings, "scope_url", "https://scope.example")
    monkeypatch.setattr(settings, "scope_mode", "decide")
    monkeypatch.setattr(settings, "scope_min_observers", 1)
    asked = []

    async def lookup(url, h, ptype, since=None):
        asked.append(since)
        return {"observers": 1, "repeated_by": 1, "direct_by": 0, "paths": ["ABBA"]}

    monkeypatch.setattr(delivery, "scope_lookup", lookup)
    sends = []
    ob = _ob(sends)
    asyncio.run(_run(fast, ob))
    assert sends == [] and ob.skipped == "CoreScope: 1 observer heard a repeat" and ob.carried == "scope"
    assert asked and asked[0] == ob.sent_at                         # observations before the send are not ours
    rows = fast.recent_outcomes() * 3
    assert health.unheard_streak(rows) == 0 and fast.stats()["windows"]["1h"]["carried"] == 1


class _FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_the_lookup_is_by_hash_and_drops_observations_of_an_earlier_packet(monkeypatch):
    import httpx
    calls = []
    sent = 1790882821.0                                              # 2026-10-01 19:27:01Z
    data = {"packets": [{"hash": "df8d", "observations": [
        {"observer_id": "A", "path_json": '["ABBA"]', "timestamp": "2026-10-01T19:27:02.000Z"},
        {"observer_id": "B", "path_json": "[]", "timestamp": "2026-10-01T19:27:03Z"},
        {"observer_id": "C", "path_json": '["ABBA"]', "timestamp": "2026-10-01T15:02:00Z"},   # hours before
    ]}]}

    class Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            calls.append((url, params))
            return _FakeResponse(data)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    got = asyncio.run(delivery.scope_lookup("https://scope.example/", "df8d", 6, since=sent))
    assert got == {"observers": 2, "repeated_by": 1, "direct_by": 1, "paths": ["ABBA"]}
    assert calls == [("https://scope.example/api/packets", {"hash": "df8d", "expand": "observations", "limit": "5"})]
    all_of_them = asyncio.run(delivery.scope_lookup("https://scope.example", "df8d", 6))
    assert all_of_them["observers"] == 3
    data["packets"][0]["observations"] = data["packets"][0]["observations"][2:]
    assert asyncio.run(delivery.scope_lookup("https://scope.example", "df8d", 6, since=sent)) is None


# -- a multi-packet answer's row ---------------------------------------------------------


def test_each_packet_of_an_answer_keeps_its_own_result(fast, monkeypatch):
    monkeypatch.setattr(settings, "retransmit_max", 0)
    ev = {"delivery": None}
    payloads = [bytes([0x60 + i, 0, 0]) + bytes(16) for i in range(3)]
    obs = [_ob([], packet_hash(6, p), ev=ev) for p in payloads]

    async def go():
        tasks = [fast.track(o) for o in obs]
        await asyncio.sleep(0.01)
        fast.on_rx_log(_echo(payloads[0]))
        fast.on_rx_log(_echo(payloads[2]))
        await asyncio.gather(*tasks)

    asyncio.run(go())
    d = ev["delivery"]
    assert d["result"] == "batch" and d["packets"] == 3 and d["heard"] == 2 and d["pending"] == 0
    assert [p["result"] for p in d["parts"]] == ["echoed", "no_echo", "echoed"]


def test_one_packet_events_keep_the_plain_outcome(fast):
    ev = {"delivery": None}
    payload = b"\x70\x00\x00" + bytes(16)
    ob = _ob([], packet_hash(6, payload), ev=ev)

    async def go():
        task = fast.track(ob)
        await asyncio.sleep(0.01)
        fast.on_rx_log(_echo(payload))
        await task

    asyncio.run(go())
    assert ev["delivery"]["result"] == "echoed" and "parts" not in ev["delivery"]


def test_batch_summary_counts_a_corescope_repeat_as_heard():
    s = batch_summary([{"result": "no_echo", "echo": False, "resent": 1, "observed_repeats": 3},
                       {"result": "echoed", "echo": True, "resent": 0}, None])
    assert s["heard"] == 2 and s["pending"] == 1 and s["resent"] == 1 and s["parts"][2] is None


# -- the radio ---------------------------------------------------------------------------


class _Res:
    def __init__(self, ok=True):
        self.type = EventType.OK if ok else EventType.ERROR
        self.payload = None if ok else "nope"


class Commands:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    async def get_channel(self, idx):
        ev = _Res()
        ev.type = EventType.CHANNEL_INFO
        ev.payload = {"channel_name": "#meshwx", "channel_secret": SECRET}
        return ev

    async def send(self, frame, expect):
        self.calls.append(("data", time.monotonic(), bytes(frame)))
        return _Res(self.ok)

    async def send_chan_msg(self, channel, text, timestamp=None):
        self.calls.append(("text", time.monotonic(), text, int.from_bytes(timestamp, "little")))
        return _Res(self.ok)


class MC:
    def __init__(self, ok=True):
        self.commands = Commands(ok)
        self.self_info = {"name": "WX-AUS", "public_key": "99" * 32}


def _radio(monkeypatch, ok=True):
    monkeypatch.setattr(settings, "tx_enabled", True)
    r = MeshcoreRadio()
    r._mc = MC(ok)
    r._channel_idx = r._data_channel_idx = 1
    r._channel_secrets = {}
    tracked = []
    monkeypatch.setattr(radio_mod.delivery_tracker, "track", tracked.append)
    return r, tracked


def test_every_send_waits_its_turn_two_seconds_after_the_last(monkeypatch):
    """A resend used to go out half a second after the next packet of the
    same answer, and text replies never waited at all."""
    monkeypatch.setattr(radio_mod, "TX_GAP_S", 0.2)
    r, tracked = _radio(monkeypatch)

    async def go():
        await r.send_channel_data(b"\x01")
        await asyncio.gather(tracked[0].resend(1), r.send_channel_message(1, "wx austin"), r.send_channel_data(b"\x02"))

    asyncio.run(go())
    times = [c[1] for c in r._mc.commands.calls]
    assert len(times) == 4
    assert all(b - a >= 0.19 for a, b in zip(times, times[1:]))


def test_a_refused_text_send_is_not_reported_as_sent(monkeypatch):
    monkeypatch.setattr(radio_mod, "TX_GAP_S", 0)
    r, tracked = _radio(monkeypatch, ok=False)
    assert asyncio.run(r.send_channel_message(1, "wx austin")) is False and tracked == []
    assert asyncio.run(r.send_channel_data(b"\x01")) is False and tracked == []


def test_no_resend_once_the_link_is_lost(monkeypatch):
    monkeypatch.setattr(radio_mod, "TX_GAP_S", 0)
    r, tracked = _radio(monkeypatch)

    async def go():
        assert await r.send_channel_message(1, "wx austin") is True
        assert await r.send_channel_data(b"\x01") is True
        r._lost = True
        return [await ob.resend(1) for ob in tracked]

    assert asyncio.run(go()) == [False, False]
    assert len(r._mc.commands.calls) == 2


def test_two_replies_with_one_text_in_one_second_are_different_packets(monkeypatch):
    """Same text, same second: the same packet, and every node drops the
    second as a copy of the first."""
    monkeypatch.setattr(radio_mod, "TX_GAP_S", 0)
    r, tracked = _radio(monkeypatch)

    async def go():
        await r.send_channel_message(1, "Austin, TX: 88F")
        await r.send_channel_message(1, "Austin, TX: 88F")

    asyncio.run(go())
    stamps = [c[3] for c in r._mc.commands.calls]
    assert stamps[1] == stamps[0] + 1 and tracked[0].hash != tracked[1].hash


def test_the_text_budget_is_bytes(monkeypatch):
    """A reply with a degree sign or accents used to fit by characters and
    not by bytes: the firmware clipped it, or the node never heard its echo."""
    monkeypatch.setattr(radio_mod, "TX_GAP_S", 0)
    r, tracked = _radio(monkeypatch)
    assert r.channel_text_budget() == 147
    asyncio.run(r.send_channel_message(1, "é" * 100))
    sent = r._mc.commands.calls[0][2]
    assert len(sent.encode()) <= 147 and tracked[0].echo_visible
    fit = channel_fit("; ".join(f"Bogotá {i}°" for i in range(40)), 147)
    assert len(fit.encode()) <= 147 and fit.endswith("… DM me for all")


# -- answering a relayed request ---------------------------------------------------------


def test_an_answer_waits_for_the_repeaters(monkeypatch):
    monkeypatch.setattr(settings, "relayed_reply_delay_s", 1.0)
    for _ in range(20):
        assert 101.0 <= reply_not_before(100.0) <= 101.5
    monkeypatch.setattr(settings, "relayed_reply_delay_s", 0.0)
    assert reply_not_before(100.0) == 100.0


@pytest.mark.parametrize("hops", [None, 0, 1, 3])
def test_every_request_waits_however_it_came(monkeypatch, tmp_path, hops):
    """Heard direct or through repeaters, as a datagram or as typed text."""
    from meshcore_weather import main as main_mod
    from meshcore_weather.main import WeatherBot
    from meshcore_weather.protocol import v5
    from tests.test_console import ChannelFakeRadio
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "tx_enabled", True)
    monkeypatch.setattr(settings, "relayed_reply_delay_s", 1.0)
    monkeypatch.setattr(settings, "reply_mode", "channel")
    waits = []

    async def note(t):
        waits.append(t - time.monotonic())

    class Responder:
        async def handle_request(self, text, key, ev=None, not_before=0.0, again=False, earlier=None, packed=None):
            await note(not_before)
            return "1 packet(s), 20 B"

    monkeypatch.setattr(main_mod, "wait_until", note)
    bot = WeatherBot()
    bot.radio = ChannelFakeRadio()
    bot.radio.public_key = "1d04" + "00" * 30
    bot._broadcaster = Responder()

    async def go():
        await bot._handle_channel_request(v5.Request(
            seq=1, bot=0x041D, sender_prefix="aabbccddeeff", ts=1789660000, text=">d"), hops)
        await bot._handle_channel_message(str(bot.radio.channel_idx), "Tommy", "help", hops)
    asyncio.run(go())
    assert len(waits) == 2 and all(0.8 < w <= 1.5 for w in waits)


# -- an answer sent afresh replaces the last one's echo resends ------------------------------


def test_a_superseded_packet_is_not_resent(fast):
    sends, ev, other = [], {"id": 1}, {"id": 2}

    async def go():
        a, b = _ob(sends, h="aa" * 8, ev=ev), _ob(sends, h="bb" * 8, ev=ev)
        c = _ob(sends, h="cc" * 8, ev=other)
        tasks = [fast.track(o) for o in (a, b, c)]
        await asyncio.sleep(0)
        assert fast.supersede(ev) == 2 and fast.supersede(ev) == 0 and fast.supersede(None) == 0
        assert fast.heard("aa" * 8)                    # a resend already queued for the air stays home
        await asyncio.gather(*tasks)
        return a, b, c
    a, b, c = asyncio.run(go())
    assert a.skipped == b.skipped == delivery.SUPERSEDED and a.attempts == 1
    assert sends == [1] and c.attempts == 2            # only the other answer's packet went again


def test_a_resend_waiting_for_the_air_is_superseded_too(fast):
    ev = {"id": 1}

    async def go():
        gate = asyncio.Event()

        async def resend(attempt):
            await gate.wait()
            return None if fast.heard("ab" * 8) else True
        ob = Outbound(kind="channel_data", hash="ab" * 8, resend=resend, window_s=0.02, ev=ev)
        task = fast.track(ob)
        await asyncio.sleep(0.06)
        assert fast.supersede(ev) == 1
        gate.set()
        await task
        return ob
    ob = asyncio.run(go())
    assert ob.attempts == 1 and ob.skipped == delivery.SUPERSEDED


def test_a_resend_already_handed_to_the_radio_is_waited_for(fast):
    ev = {"id": 1}

    async def go():
        async def resend(attempt):
            assert fast.supersede(ev) == 1             # past its last check: it goes out
            return True
        ob = Outbound(kind="channel_data", hash="ab" * 8, resend=resend, window_s=0.05, ev=ev)
        await asyncio.wait_for(fast.track(ob), 2)
        return ob
    ob = asyncio.run(go())
    assert ob.attempts == 2 and ob.skipped is None and DeliveryTracker.outcome(ob)["result"] == "no_echo"


@pytest.mark.asyncio
async def test_the_scheduler_holds_the_first_packet_until_not_before(monkeypatch):
    from unittest.mock import MagicMock

    import meshcore_weather.schedule.scheduler as sched_mod
    from meshcore_weather.parser.weather import WeatherStore
    from meshcore_weather.protocol import v5
    monkeypatch.setattr(sched_mod, "TX_SPACING", 0)
    radio = MagicMock()
    radio._mc = MagicMock()
    radio._mc.self_info = {"public_key": "1d04" + "00" * 30}
    at = []

    async def send(data, data_type=0xFF10, ev=None):
        at.append(time.monotonic())
        return True

    radio.send_channel_data = send
    s = sched_mod.Scheduler(WeatherStore(), radio)
    t0 = time.monotonic()
    await s.transmit([v5.encode_cancel(7, 1, event=3, office=35, etn=1)], "t", not_before=t0 + 0.15)
    assert at[0] - t0 >= 0.14
