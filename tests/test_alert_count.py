"""The alert count: one byte after the last field of a Digest and of
Observations, how many Warning and Cancel packets the bot handed to its radio
before that packet, mod 256."""

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

import meshcore_weather.schedule.scheduler as sched_mod
from meshcore_weather.config import settings
from meshcore_weather.meshcore.radio import MAX_CHANNEL_DATA
from meshcore_weather.protocol import v5
from meshcore_weather.protocol import v5_builders as b
from meshcore_weather.schedule import executor as ex
from tests.test_alert_list import LOG, Bot, warning
from tests.test_send_path import _radio
from tests.test_v5_builders import _aged_metar_store

HOUR = 3600


@pytest.fixture
def bot(monkeypatch, tmp_path):
    """A bot that restored a count of 0, so the byte is on the air."""
    made = Bot(monkeypatch, tmp_path)
    made.s._alerts_hold_until = None
    return made


def cancel(etn):
    return v5.encode_cancel(0, 1, event=3, office=35, etn=etn)


def digest(count=0):
    return v5.encode_digest(0, 1, now_min=1, feed_health=0, entries=[(3, 35, n, 100) for n in range(count)])


def send(bot, *msgs, **kw):
    return asyncio.run(bot.s.transmit(list(msgs), "t", **kw))


def test_the_count_is_the_alert_packets_before_the_carrier(bot):
    def count():
        send(bot, digest())
        return bot.messages()[-1]["alerts_sent"]
    assert count() == 0
    bot.active.append(warning(1, "TO", "W"))
    bot.tick()                                               # new
    assert count() == 1
    bot.move(120)
    bot.tick()                                               # the repeat, under its own number
    assert bot.names().count("warning") == 2 and count() == 2
    bot.ask(">w TO.W.EWX.1")                                 # an answer
    assert count() == 3
    bot.active.clear()
    bot.move(120)
    bot.tick()
    assert "cancel" in bot.names() and count() == 4
    before = len(bot.took)
    send(bot, v5.encode_text(0, 1, subject=v5.SUBJECT_AFD, group=0, idx=0, total=1, text="x"),
         v5.encode_not_available(0, 1, request="w", reason=0),
         v5.encode_forecast(0, 1, point=1, issued_min=1, first_period=0,
                            periods=[{"high_f": 70, "low_f": 50, "pop_pct": 0, "sky": 1}]))
    assert len(bot.took) == before + 3 and count() == 4 and count() == 4        # nor the lists themselves


def test_two_carriers_differ_by_the_alert_numbers_between_them(bot):
    send(bot, digest(), cancel(1), cancel(2), digest(), cancel(3), digest())
    a, _, _, c, _, d = bot.messages()
    assert (c["alerts_sent"] - a["alerts_sent"], d["alerts_sent"] - c["alerts_sent"]) == (2, 1)
    assert (c["seq"] - a["seq"]) & 0xFF == 3


def test_an_unconfirmed_alert_counts_and_uses_no_number(bot):
    refused = []

    def takes(data):
        if data[3] >> 4 == v5.TYPE_CANCEL and not refused:
            refused.append(data)
            return False
        return True
    bot.takes = takes
    seq = bot.s.next_seq
    send(bot, cancel(1), cancel(2), digest())
    ds = bot.messages()
    assert [d["seq"] for d in ds] == [seq, (seq + 1) & 0xFF] and ds[-1]["alerts_sent"] == 2


def test_an_alert_with_transmit_off_does_not_count(bot, monkeypatch):
    monkeypatch.setattr(settings, "tx_enabled", False)
    send(bot, cancel(1))
    assert bot.s._alerts_sent == 0 and bot.saved()["alerts_sent"] == 0


def test_a_resend_and_part_do_not_count(bot, monkeypatch):
    r, tracked = _radio(monkeypatch)
    bot.radio.send_channel_data = r.send_channel_data
    send(bot, cancel(1))
    assert asyncio.run(tracked[0].resend(1)) is True and len(r._mc.commands.calls) == 2
    assert bot.s._alerts_sent == 1
    text = v5.encode_text(0, 1, subject=v5.SUBJECT_AFD, group=9, idx=1, total=2, text="x")
    send(bot, text, keep_groups=True)
    assert bot.s._alerts_sent == 1


def test_the_count_wraps(bot):
    bot.s._alerts_sent = 255
    send(bot, digest(), cancel(1), digest())
    assert [m.get("alerts_sent") for m in bot.messages()] == [255, None, 0]
    assert bot.saved()["alerts_sent"] == 0


# -- Saved and restored ----------------------------------------------------------------


def test_the_count_is_saved_past_the_batch_and_restored(bot, monkeypatch, caplog):
    bot.s._alerts_sent, bot.s._next_seq = 254, 10
    during, synced = [], []
    monkeypatch.setattr(sched_mod.os, "fsync", lambda fd: synced.append(fd))

    def takes(data):
        saved = bot.saved()
        during.append((saved["next_seq"], saved["alerts_sent"]))
        return data[3] >> 4 != v5.TYPE_DIGEST
    bot.takes = takes
    send(bot, cancel(1), cancel(2), cancel(3), digest())
    assert during == [(14, 1)] * 4                           # 254 + 3 wraps; the list is no alert
    assert len(synced) == 2                                  # the file, then its directory
    assert (bot.saved()["next_seq"], bot.saved()["alerts_sent"]) == (13, 1)
    send(bot, digest())
    assert len(synced) == 2                                  # no alert in the batch: not flushed
    with caplog.at_level(logging.INFO, logger=LOG):
        bot.start()
    assert bot.s._alerts_sent == 1 and bot.s._alerts_hold_until is None
    assert "next seq 13, alert count 1, " in caplog.text and "No saved alert count" not in caplog.text


@pytest.mark.parametrize("how", ["switched off", "cancelled"])
def test_an_alert_cut_off_in_the_radio_call_counts(bot, monkeypatch, how):
    async def go():
        inside = asyncio.Event()

        async def slow(data, data_type=0xFF10, ev=None):
            inside.set()
            if how == "switched off":
                monkeypatch.setattr(settings, "tx_enabled", False)
                return False
            await asyncio.sleep(60)
        bot.radio.send_channel_data = slow
        task = asyncio.create_task(bot.s.transmit([cancel(1)], "t"))
        await inside.wait()
        if how == "cancelled":
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(go())
    assert bot.s._alerts_sent == 1
    bot.s._save_state()                                      # as a stop does
    assert bot.saved()["alerts_sent"] == 1


def test_a_save_during_a_batch_keeps_the_numbers_ahead(bot):
    bot.s._next_seq = 20
    seen = []

    def takes(data):
        bot.s._save_state()                                  # a tick ends while the answer goes out
        seen.append((bot.saved()["next_seq"], bot.saved()["alerts_sent"]))
        return True
    bot.takes = takes
    send(bot, cancel(1), cancel(2), cancel(3))
    assert seen == [(23, 3)] * 3
    assert (bot.saved()["next_seq"], bot.saved()["alerts_sent"]) == (23, 3) and bot.s._ahead is None


def test_a_cancelled_batch_leaves_the_numbers_ahead_until_the_next(bot):
    bot.s._next_seq = 20

    async def go():
        async def hang(data, data_type=0xFF10, ev=None):
            await asyncio.sleep(60)
        bot.radio.send_channel_data = hang
        task = asyncio.create_task(bot.s.transmit([cancel(1), cancel(2)], "t"))
        await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(go())
    bot.s._save_state()
    assert (bot.saved()["next_seq"], bot.saved()["alerts_sent"]) == (22, 2)
    bot.radio.send_channel_data = bot.send
    send(bot, digest())
    assert (bot.saved()["next_seq"], bot.saved()["alerts_sent"]) == (21, 1)


def test_an_answer_that_outlives_a_reconnect_leaves_the_new_numbers(bot):
    old = bot.s
    old._next_seq = 20

    async def go():
        gate = asyncio.Event()

        async def lost(data, data_type=0xFF10, ev=None):
            await gate.wait()
            return False
        old.radio.send_channel_data = lost
        answer = asyncio.create_task(old.transmit([cancel(1), cancel(2)], "answer"))
        await asyncio.sleep(0.01)
        await old.stop()
        new = sched_mod.Scheduler(old.store, SimpleNamespace(send_channel_data=bot.send, _mc=None))
        new._load_state()
        await new.transmit([cancel(3)], "new")
        assert (bot.saved()["next_seq"], bot.saved()["alerts_sent"]) == (23, 3)
        gate.set()
        await answer
    asyncio.run(go())
    assert (bot.saved()["next_seq"], bot.saved()["alerts_sent"]) == (23, 3)


# -- Nothing saved ---------------------------------------------------------------------


GOOD = {"warnings": {}, "next_seq": 5, "alerts_sent": 9, "alerts_hold_s": 0}


@pytest.mark.parametrize("content", [
    None, "not json", "[]", json.dumps({"warnings": {}, "next_seq": 5}),
    json.dumps({**GOOD, "alerts_sent": 256}), json.dumps({**GOOD, "alerts_sent": True}),
    json.dumps({**GOOD, "alerts_sent": 9.5}), json.dumps({**GOOD, "alerts_sent": "9"}),
    json.dumps({k: v for k, v in GOOD.items() if k != "alerts_hold_s"}),
    json.dumps({**GOOD, "alerts_hold_s": -1}), json.dumps({**GOOD, "alerts_hold_s": 1e9}),
    json.dumps({**GOOD, "last_run": 7}),                     # an exception elsewhere in the file
])
def test_nothing_saved_leaves_the_byte_off_for_seven_hours(monkeypatch, tmp_path, caplog, content):
    if content is not None:
        sched_mod._STATE_PATH.write_text(content)
    with caplog.at_level(logging.INFO, logger=LOG):
        bot = Bot(monkeypatch, tmp_path)
        assert "No saved alert count: lists and readings go out without one for 420 min" in caplog.text
        assert bot.s._alerts_sent == 0
        send(bot, cancel(1), digest())
        assert "alerts_sent" not in bot.messages()[-1]
        bot.now += 30 * HOUR                                 # the wall clock jumps: the hold does not end
        send(bot, digest())
        assert "alerts_sent" not in bot.messages()[-1]
        bot.move(3 * HOUR)
        bot.s._save_state()
        caplog.clear()
        bot.now += 10 * HOUR                                 # down for ten hours, which do not count
        bot.mono = 5.0
        bot.start()
        assert "without one for 240 min" in caplog.text
        bot.move(4 * HOUR - 1)
        send(bot, digest())
        assert "alerts_sent" not in bot.messages()[-1] and "starts at" not in caplog.text
        bot.move(1)
        send(bot, digest())
        assert bot.messages()[-1]["alerts_sent"] == 1 and "The alert count starts at 1" in caplog.text
    assert bot.saved()["alerts_hold_s"] == 0


# -- On the air ------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["scheduled list", "scheduled readings", ">d", ">w", ">o", ">o KAUS"])
def test_every_list_and_readings_carries_the_count(bot, monkeypatch, how):
    store = _aged_metar_store([(5, "KAUS 151153Z 18005KT 10SM CLR 20/10 A3001"),
                               (15, "KATT 151153Z 18005KT 10SM CLR 20/10 A3001")])
    bot.app.store = bot.s.store = store
    monkeypatch.setattr(sched_mod.resolver, "_home", (30.27, -97.74))
    bot.s._alerts_sent = 77
    if how.startswith("scheduled"):
        job = "digest" if how.endswith("list") else "observations"
        shown = bot.s.preview(bot.s._config.get_job(job))["packets"]
        asyncio.run(bot.s.run_job_now(job))
        assert shown == [len(bot.took[-1])]
    else:
        bot.ask(how)
    last = bot.messages()[-1]
    assert last["name"] == ("digest" if how in ("scheduled list", ">d", ">w") else "observations")
    assert last["alerts_sent"] == 77 and len(bot.took[-1]) <= v5.MAX_SEND
    bot.s._alerts_hold_until = bot.mono + 60
    if how.startswith("scheduled"):
        assert bot.s.preview(bot.s._config.get_job(job))["packets"] == [shown[0] - 1]


def test_a_full_list_with_the_count_is_161_bytes(bot, monkeypatch):
    r, _tracked = _radio(monkeypatch)
    bot.radio.send_channel_data = r.send_channel_data
    bot.active.extend(warning(n) for n in range(1, 31))
    ctx = bot.s.context()
    job = bot.s._config.get_job("digest")
    n, size = send(bot, *ex.BroadcastExecutor().run_job(job, ctx))
    assert (n, size) == (1, 161) and v5.MAX_SEND < size <= MAX_CHANNEL_DATA == v5.MAX_DATA
    assert b.MAX_DIGEST == 25
