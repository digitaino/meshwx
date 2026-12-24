"""The alert list (Digest) that follows a warning or a cancel, and every list
built when its turn on the air has come.

Five minutes after the first alert packet no list has followed, at most once
every 15 minutes, past the hourly ceiling, and again five minutes later when
the radio did not take it. Any list the radio takes settles the one owed.
"""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import meshcore_weather.protocol.broadcaster as app_mod
import meshcore_weather.schedule.scheduler as sched_mod
from meshcore_weather.config import settings
from meshcore_weather.parser.weather import WeatherStore
from meshcore_weather.protocol import v5
from meshcore_weather.protocol import v5_builders as b
from meshcore_weather.protocol.coverage import Coverage
from meshcore_weather.schedule import executor as ex
from meshcore_weather.schedule import store as store_module

LOG = "meshcore_weather.schedule.scheduler"


def warning(etn, phen="FA", sig="Y", hours=12.0):
    now = datetime.now(UTC)
    return {
        "event_code": b.tables.event_code(f"{phen}.{sig}"), "vtec_office": "EWX", "vtec_etn": etn,
        "vtec_phenomenon": phen, "vtec_significance": sig, "expires_at": now + timedelta(hours=hours),
        "onset_unix_min": int(now.timestamp() // 60), "ugcs": ["TXC453"], "zones": [],
        "vertices": [(30.30, -97.90), (30.45, -97.85), (30.40, -97.60), (30.25, -97.65)],
        "hail_qin": 0, "wind_mph": 0, "tornado_tag": 0, "flood_source": 0, "flood_damage": 0,
        "headline": f"{phen}.{sig} {etn}", "description": "",
    }


class Bot:
    """The responder and its scheduler on a clock the test moves. `active` is
    the weather; only the warnings job runs on its own unless a test says so."""

    def __init__(self, monkeypatch, tmp_path):
        self.monkeypatch = monkeypatch
        self.now = float(int(time.time()))
        self.mono = 1000.0
        self.active: list[dict] = []
        self.handed: list[tuple[float, bytes]] = []          # everything the radio was given, and when
        self.took: list[bytes] = []
        self.takes = lambda data: True
        clock = SimpleNamespace(time=lambda: self.now, monotonic=lambda: self.mono)
        for mod in (sched_mod, ex, b):
            monkeypatch.setattr(mod, "time", clock)
        monkeypatch.setattr(sched_mod, "TX_SPACING", 0)
        for mod in (ex, app_mod):
            monkeypatch.setattr(mod, "extract_active_warnings", lambda store, coverage=None: list(self.active))
        cfg = tmp_path / "broadcast_config.json"
        monkeypatch.setattr(store_module, "CONFIG_PATH", cfg)
        monkeypatch.setattr(sched_mod, "CONFIG_PATH", cfg)
        self.start()

    def start(self, run=("warnings", "digest")):
        """A bot process: the state file is what it knows of the last one."""
        self.radio = MagicMock()
        self.radio._mc.self_info = {"public_key": "1d04" + "00" * 30}
        self.radio.last_advert_at = 0.0
        self.radio.send_channel_data = self.send
        self.app = app_mod.AppResponder(WeatherStore(), self.radio)
        self.s = self.app.scheduler
        self.s._coverage = Coverage.empty()
        self.s._load_state()
        for _ in range(2):                                   # the first load writes the file, the second reads it
            asyncio.run(self.s._reload_config())
        for job in self.s._config.jobs:
            job.enabled = job.id in run
            if job.id != "warnings":
                self.s._last_run.setdefault(job.id, self.now)      # nothing due yet but the warnings
        self.s._plan_start(self.now)

    async def send(self, data, data_type=0xFF10, ev=None):
        self.handed.append((self.now, bytes(data)))
        await asyncio.sleep(0)
        ok = settings.tx_enabled and self.takes(bytes(data))
        if ok:
            self.took.append(bytes(data))
        return ok

    def move(self, seconds):
        self.now += seconds
        self.mono += seconds

    def tick(self):
        return asyncio.run(self.s.tick())

    def run(self, seconds, before_tick=None):
        """Ticks every 30 s for so long, the first one 30 s from now."""
        for _ in range(int(seconds // 30)):
            self.move(30)
            if before_tick is not None:
                before_tick()
            self.tick()

    def ask(self, text, sender=None):
        return asyncio.run(self.app.handle_request(text, sender or f"{text}{len(self.handed)}"))

    def messages(self):
        return [v5.decode(m) for m in self.took]

    def names(self):
        return [m["name"] for m in self.messages()]

    def lists_at(self, since):
        """Minutes past `since` at which the radio was given a list."""
        return [(t - since) / 60 for t, m in self.handed if m[3] >> 4 == v5.TYPE_DIGEST]

    def saved(self):
        return json.loads(sched_mod._STATE_PATH.read_text())


@pytest.fixture
def bot(monkeypatch, tmp_path):
    return Bot(monkeypatch, tmp_path)


# -- When it goes out ------------------------------------------------------------------


def test_a_list_follows_the_first_alert_by_five_minutes(bot, caplog):
    start = bot.now
    bot.active.append(warning(1))
    with caplog.at_level(logging.INFO, logger=LOG):
        bot.tick()
        assert bot.names() == ["warning"] and "Alert list due in 300 s" in caplog.text
        assert bot.s.job_status("digest")["next_run_in_seconds"] == 300
        bot.run(270)
        assert bot.names() == ["warning"]                    # 4:30: nothing yet
        bot.run(30)
    assert bot.names() == ["warning", "digest"] and bot.lists_at(start) == [5]
    assert [e["etn"] for e in bot.messages()[1]["entries"]] == [1]
    assert "job digest (digest, after an alert): 1 packet(s), 16 bytes" in caplog.text
    assert "no longer due" not in caplog.text
    bot.run(3600)
    assert bot.lists_at(start) == [5]                        # one alert, one list
    assert bot.s._last_run["digest"] == start + 300          # and the three hours count from it


def test_a_cancel_is_followed_by_the_same_list(bot):
    bot.active.append(warning(1))
    bot.tick()
    bot.run(300)
    assert bot.names() == ["warning", "digest"]
    bot.active.clear()
    bot.run(1200)
    names = bot.names()
    assert names == ["warning", "digest", "cancel", "digest"] and bot.messages()[-1]["entries"] == []
    sent = [t for t, _ in bot.handed]
    assert sent[3] - sent[2] >= 300 and sent[3] - sent[1] == 900        # not one minute; 15 since the last


def test_a_run_of_alerts_does_not_move_the_list(bot):
    start = bot.now

    def another():
        minutes = (bot.now - start) / 60
        if minutes % 2 == 0 and minutes < 60:
            bot.active.append(warning(1 + int(minutes)))
    another()
    bot.tick()
    bot.run(3600, another)
    assert bot.lists_at(start) == [5, 20, 35, 50]
    bot.run(1800)
    assert bot.lists_at(start) == [5, 20, 35, 50, 65] and bot.names().count("warning") == 30


@pytest.mark.parametrize("how", ["scheduled", ">d", ">w"])
def test_any_list_the_radio_takes_settles_the_one_owed(bot, caplog, how):
    bot.active.append(warning(1))
    bot.tick()
    bot.move(60)
    with caplog.at_level(logging.INFO, logger=LOG):
        if how == "scheduled":
            asyncio.run(bot.s.run_job_now("digest"))
        else:
            bot.ask(how)
    assert bot.s._list_owed_since is None and "Alert list no longer due: " in caplog.text
    assert bot.saved()["alert_list"]["owed_since"] is None
    count = bot.names().count("digest")
    bot.run(900)
    assert bot.names().count("digest") == count == 1
    bot.active.append(warning(2))                            # an alert after it owes a new one
    bot.run(120)
    assert bot.s._list_owed_since is not None
    bot.run(330)
    assert bot.names().count("digest") == 2


def test_a_w_answer_owes_no_list(bot):
    bot.active.append(warning(1))
    bot.ask(">w FA.Y.EWX.1")
    assert bot.names() == ["warning"] and bot.s._list_owed_since is None


def test_warnings_sent_by_hand_owe_a_list(bot):
    bot.active.append(warning(1))
    asyncio.run(bot.s.run_job_now("warnings"))
    assert bot.names() == ["warning"] and bot.s._list_owed_since == bot.now


# -- Room, refusals, failures ----------------------------------------------------------


def test_the_list_goes_out_with_the_ceiling_spent(bot, monkeypatch):
    bot.active.append(warning(1))
    bot.tick()
    monkeypatch.setattr(settings, "scheduled_packets_per_hour", 1)
    bot.run(300)
    assert bot.names() == ["warning", "digest"]
    bot.s._last_run["digest"] = bot.now - 3 * 3600           # the scheduled one, due
    bot.s._hold_until.clear()
    bot.tick()
    assert bot.names() == ["warning", "digest", "digest"]
    st = bot.s.ceiling_status()
    assert st["used"] == 3 and st["jobs_waited"] == [] and bot.s.job_status("digest")["waiting_since"] is None


def test_the_ceiling_still_holds_lists_that_run_too_often(bot, monkeypatch):
    bot.s._config.get_job("digest").interval_minutes = 5
    bot.s._hold_until.clear()
    monkeypatch.setattr(settings, "scheduled_packets_per_hour", 1)
    bot.s._sched_sent.append(bot.now)
    bot.run(870)
    assert not bot.took and bot.s.ceiling_status()["jobs_waited"] == ["digest"]
    bot.run(30)
    assert bot.names() == ["digest"]                         # 15 minutes after its last run


@pytest.mark.parametrize("path", ["after an alert", "scheduled"])
def test_a_list_the_radio_refuses_is_tried_again(bot, caplog, path):
    bot.active.append(warning(1))
    bot.tick()
    last = bot.s._last_run["digest"]
    if path == "scheduled":
        bot.s._list_owed_since = None
        last = bot.s._last_run["digest"] = bot.now - 3 * 3600 + 300
        bot.s._hold_until.clear()
    bot.takes = lambda data: data[3] >> 4 != v5.TYPE_DIGEST
    start = bot.now
    with caplog.at_level(logging.WARNING, logger=LOG):
        bot.run(570)
    assert bot.lists_at(start) == [5] and bot.s._last_run["digest"] == last
    assert bot.s.job_status("digest")["last_result"]["reason"] == "the radio did not take the packets"
    assert "The radio did not take the alert list; trying again in 300 s" in caplog.text
    assert bot.s.ceiling_status()["used"] == 1               # the warning alone
    bot.takes = lambda data: True
    bot.run(30)
    assert bot.lists_at(start) == [5, 10] and bot.names() == ["warning", "digest"]
    assert bot.s._list_owed_since is None and bot.s._last_run["digest"] == bot.now


def test_a_refused_list_is_tried_once_in_five_minutes(bot):
    bot.active.append(warning(1))
    bot.tick()
    start = bot.now
    bot.s._last_run["digest"] = start - 3 * 3600 + 300       # due together with the one owed
    bot.s._hold_until.clear()
    bot.takes = lambda data: False
    bot.run(3600)
    assert bot.lists_at(start) == [5 * n for n in range(1, 13)]
    bot.tick()                                               # a second tick in the wait sends nothing
    assert len(bot.lists_at(start)) == 12


def test_a_failed_build_keeps_the_list_owed(bot, monkeypatch):
    bot.active.append(warning(1))
    bot.tick()
    seq, real = bot.s.next_seq, b.digest_message

    def broken(*a, **k):
        raise RuntimeError("no list")
    monkeypatch.setattr(b, "digest_message", broken)
    bot.run(300)
    assert bot.names() == ["warning"] and bot.s.next_seq == seq and bot.s._list_owed_since is not None
    monkeypatch.setattr(b, "digest_message", real)
    bot.run(270)
    assert bot.names() == ["warning"]
    bot.run(30)
    assert bot.names() == ["warning", "digest"] and bot.messages()[1]["seq"] == seq


@pytest.mark.parametrize("ask,first", [(">d", []), (">w", ["warning"])])
def test_a_failed_build_answers_not_available(bot, monkeypatch, ask, first):
    bot.active.append(warning(1))
    bot.s._list_owed_since = bot.now

    def broken(*a, **k):
        raise RuntimeError("no list")
    monkeypatch.setattr(b, "digest_message", broken)
    bot.ask(ask)
    assert bot.names() == first + ["not_available"]
    refusal = bot.messages()[-1]
    assert refusal["reason"] == v5.REASON_BOT_ERROR and refusal["request"] == ask[1]
    assert bot.s._list_owed_since is not None


# -- Restarts, switches, clocks --------------------------------------------------------


def test_an_owed_list_survives_a_restart(bot):
    bot.active.append(warning(1))
    bot.tick()
    bot.move(600)
    bot.start()                                              # overdue: the first tick, whatever the start offsets
    assert bot.s._hold_until["digest"] > bot.now
    bot.tick()
    assert bot.names() == ["warning", "digest"]
    bot.active.append(warning(2))
    bot.run(120)
    sent_at = bot.s._alert_list_at
    bot.start()
    assert bot.s._alert_list_at == sent_at and bot.s._list_due_at() == sent_at + 900
    bot.run(750)
    assert bot.names().count("digest") == 1
    bot.run(30)
    assert bot.names().count("digest") == 2


def test_nothing_is_owed_with_transmit_off_or_the_digest_off(bot, monkeypatch):
    monkeypatch.setattr(settings, "tx_enabled", False)
    bot.active.append(warning(1))
    bot.tick()
    assert bot.s._list_owed_since is None
    bot.s._list_owed_since = bot.now - 400                   # owed from before: it waits
    given = len(bot.handed)
    bot.run(60)
    assert len(bot.handed) == given and bot.s._list_owed_since is not None
    monkeypatch.setattr(settings, "tx_enabled", True)
    bot.s._config.get_job("digest").enabled = False
    bot.tick()
    assert len(bot.handed) == given and bot.s._list_owed_since is None


def test_a_blocked_coverage_clears_the_list_owed(bot):
    bot.s._list_owed_since = bot.now - 400
    bot.s._coverage = Coverage.unavailable("test")
    bot.tick()
    assert not bot.handed and bot.s._list_owed_since is None


@pytest.mark.parametrize("restart", [False, True])
def test_a_clock_set_back_does_not_delay_the_list(bot, restart):
    bot.active.append(warning(1))
    bot.tick()
    bot.now -= 86400
    if restart:
        bot.start()
        bot.s._last_run["warnings"] = bot.now
    start = bot.now
    bot.tick()
    bot.run(300)
    assert bot.lists_at(start) == [5]
    bot.s._list_owed_since, bot.s._alert_list_at = bot.now + 9000, bot.now + 9000
    bot.s._list_retry_at = bot.now + 9000
    start = bot.now
    bot.tick()
    assert bot.s._list_retry_at == start + 300
    bot.run(1200)
    assert bot.lists_at(start)[-1] == 15


# -- Built when its turn has come ------------------------------------------------------


def test_a_list_is_built_after_the_batch_ahead_of_it(bot):
    bot.active.append(warning(1))

    async def go():
        await bot.s._tx_lock.acquire()                       # a batch holds the air
        ask = asyncio.create_task(bot.app.handle_request(">d", "a"))
        await asyncio.sleep(0.01)
        new = b.warning_message(0, bot.s.bot_id(), warning(2))
        bot.active.append(warning(2))
        stamped = bot.s._stamp(new, {})
        await bot.radio.send_channel_data(stamped)
        bot.s._next_seq = (bot.s._next_seq + 1) & 0xFF
        bot.s._tx_lock.release()
        await ask
    asyncio.run(go())
    alert, lst = bot.messages()
    assert (alert["name"], lst["name"]) == ("warning", "digest")
    assert lst["seq"] == (alert["seq"] + 1) & 0xFF
    assert {e["etn"] for e in lst["entries"]} == {1, 2}


def test_the_list_of_a_bare_w_is_built_after_its_warnings(bot):
    bot.active.append(warning(1))

    def takes(data):
        if data[3] >> 4 == v5.TYPE_WARNING:
            bot.active.append(warning(2))                    # it becomes active during the batch
        return True
    bot.takes = takes
    bot.ask(">w")
    assert bot.names() == ["warning", "digest"]
    assert {e["etn"] for e in bot.messages()[1]["entries"]} == {1, 2}


def test_an_item_that_builds_nothing_uses_no_number(bot):
    seq = bot.s.next_seq
    cancel = v5.encode_cancel(0, 1, event=3, office=35, etn=1)
    assert asyncio.run(bot.s.transmit([lambda: None, cancel], "t")) == (1, 8)
    assert bot.messages()[0]["seq"] == seq


def test_equal_expiries_are_listed_newest_start_first():
    first, second = warning(1), warning(2)
    second["expires_at"], second["onset_unix_min"] = first["expires_at"], first["onset_unix_min"] + 5
    for order in ([first, second], [second, first]):
        assert [e["etn"] for e in v5.decode(b.digest_message(1, 1, order, 0))["entries"]] == [2, 1]
