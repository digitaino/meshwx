# Delivery layer: envelope, header, echo, multi-packet answers, budgets

Data: `corpus/pi-data`. **The bot's own log lines in the journal cover 19 Dec 16:28 to 23 Dec 21:52 (4.2 days), not 12**; before that only systemd lines survive. 384 datagrams, 59 datagram resends, 44 app requests (all from one phone), 19 channel texts. `traffic_recent.json` adds, for 37 answers, how many CoreScope observers heard each packet repeated.

Run everything from `prototypes/delivery/` with
`PY="/Users/digitaino/DigitainoMesh & meshwx/radar-audit/.venv/bin/python"; export PYTHONDONTWRITEBYTECODE=1`.

## 1. The result in short

1. The header is not where the airtime is. One byte less saves 0.1 %, two 1.6 %, three 2.5 % of the bot's airtime.
2. Multi-packet answers are where answers are lost. A packet inside one reached 6.7 observers on average (n = 45); an answer sent alone reached 16.4 (n = 29). 14 of the 39 that the bot recorded as "echoed" were heard by at most one observer: they died after the first repeater. The likely cause is the 2 s spacing, which is shorter than the time a flood of a full packet needs to clear.
3. Two timing rules cancel each other. The app sends its one resend at 10 s; the bot ignores a copy until 12 s after its answer went out. A phone that lost the answer therefore gets silence.
4. No budget is near its limit. Nothing was refused.

None of the fixes for 2 and 3 changes the wire format.

## 2. Airtime model: correct

`tools/airtime.py` matches the firmware source in `~/DigitainoMeshCore` (v1.19.0 tree): plaintext `[type 2][len 1][data]` (`BaseChatMesh.cpp:561-580`), zero-padded AES blocks (`Utils.cpp:85-106`), 2-byte MAC, 1-byte channel hash, preamble 32 at SF <= 8 (`RadioLibWrappers.h:60`), payload max 184, data max 165 (`MeshCore.h:17-22`).

It also matches the air. An echo should take one bot transmission plus one repeater transmission (`header.py`, first-try echoes via ABBA):

| Blocks | n | model ms | measured median ms |
|---|---|---|---|
| 1 | 32 | 335 | 355 |
| 2 | 26 | 427 | 448 |
| 3 | 60 | 519 | 541 |
| 4 | 64 | 611 | 634 |
| 8 | 9 | 990 | 1015 |
| 10 | 105 | 1175 | 1200 |

The constant 20-25 ms is processing. It also shows that ABBA repeats with practically no random delay.

Corrections to the documents, not to the tool:
- The Airtime Review (1.1) says the path grows 1 byte a hop. On this mesh it is 2. A full packet is 582 ms at the bot, 613 at hop 5, 644 at hop 10.
- The spec (2.1), `delivery.py:27,58-60` and the Delivery design (fact 8) say the companion frame is 172 bytes and cite v1.17.1. It was 172 up to v1.15.0 and is **176 since v1.16.0** (`BaseSerialInterface.h:5`, commit 62f1b11d). The 157-byte limit does not move: the next size up comes back as 183 raw bytes, over both limits.
- With region scope on, a full packet comes back as 171 raw bytes: reported by v1.16.0 and later, not by v1.15.0. `echo_visible` (`delivery.py:71-76`) does not count the 4 transport bytes, so on v1.15 it would call every scoped 142-157 B packet lost and resend it.

## 3. The 4-byte header (`header.py`)

| Change | journal packets that lose/gain a block (n = 384) | airtime | radar tiles since 23 Sep (n = 772) | airtime |
|---|---|---|---|---|
| -1 B | 4 (1 %) | -0.1 % | 37 (5 %) | -0.6 % |
| -2 B | 48 (12 %) | -1.6 % | 77 (10 %) | -1.3 % |
| -3 B | 72 (19 %) | -2.5 % | 118 (15 %) | -2.0 % |
| +1 B | 33 (9 %) | +1.1 % | 94 (12 %) | +1.7 % |
| +2 B | 42 (11 %) | +1.4 % | 134 (17 %) | +2.4 % |

39 of the 48 packets that gain from -2 B are the 47-byte Forecast, 2 bytes over a threshold; the Forecast could shed them itself. On full packets each byte is 0.6 % more content.

What each byte buys: `seq` gives gap detection, copy detection and a unique hash (repeaters drop repeats); `bot` keeps state per bot; `type` carries type, flags and source. A 1-byte bot id collides with 5 bots in earshot 3.9 % of the time, with 10 bots 16.3 %; 2 bytes 0.015 % and 0.07 %.

For a v6 only: a registered range of `data_type` values could carry the type for free (the 3 bytes before `data` are always sent). It would save at most the one byte above.

**Free padding.** Median 10 B free per packet, mean 7.8; 77 % have at least 4 B free, 55 % at least 8 B. 72 of 384 (19 %) sit 1-3 B past a threshold. By type (`n`, usual size, median free): Observations 108, 147 B, 10; Forecast 39, 47 B, 14; Coverage 34, 39 B, 6; Digest 44, 13 B, 3 (one warning is 16 B, 3 past a threshold); Text 24, 157 B, 0; Area sweep 12, 155 B, 2.

**Airtime by type** (bot only): Observations 41.6 %, Radar 20.4 %, Text 9.4 %, Forecast 8.1 %, Coverage 5.9 %, Digest 5.7 %, Area sweep 4.7 %, Warnings 3.1 %, the rest 1.1 %. In all 34.8 s a day of first sends and 5.7 s a day of resends, 91 packets a day.

## 4. Delivery as the bot sees it (`echo.py`, `stats.py`, `reqdelay.py`)

| Group | n | echoed first time | after the one resend |
|---|---|---|---|
| all | 383 | 84.6 % | 96.1 % |
| scheduled | 305 | 89.2 % | 97.4 % |
| answers of 1 packet | 33 | 75.8 % | 97.0 % |
| answers of several packets | 45 | 60.0 % | 86.7 % |

Echo delay median 726 ms, p90 1,266 ms.

**Size.** Isolated scheduled packets: 9-10 blocks 86/101 first time, smaller 184/202 (Fisher p = 0.12); after the resend 95/101 against 200/202 (p = 0.018). A weak effect. Time of day is stronger: 98 % from midnight to 8 am, 82 % from 4 pm to midnight (logistic z = -3.3 for after noon, -1.2 for airtime). Splitting content into more, smaller packets is not justified.

**Resends.** 44 of 59 brought an echo. They are 24.0 s against 146.6 s of first sends (16 % on top): Observations 16, Radar 12, Digest 9, Area sweep 6, Text 6, Warnings 5, others 5.

**Answers that leave at once.** `main.py:104` waits 1-1.5 s only when the request came through a repeater. A request heard direct is answered at once, while the first repeater is repeating that request. First packet echoed first time: 10/18 when it left within 0.7 s, 19/24 otherwise. Suggestive, not proven (p = 0.18); the October note in `main.py:97` found the same for relayed requests (12 of 35 lost).

## 5. Multi-packet answers

### 5.1 Reach (`reach.py`)

| Packets | n | mean observers | median | heard by 0 or 1 |
|---|---|---|---|---|
| answer sent alone | 29 | 16.4 | 19 | 3 |
| alone, 95 B or more | 4 | 14.8 | 15 | 0 |
| inside a multi-packet answer | 45 | 6.7 | 6 | 20 |
| the same, 95 B or more | 40 | 6.6 | 7 | 17 |
| the same, echoed by ABBA | 39 | 7.7 | 8 | 14 |

Difference at 95 B or more: permutation p = 0.006; all sizes p < 0.0001. Limits: eight answers over 22 and 23 December, one mesh; only four large answers were sent alone; observers are fixed stations, not phones.

Why: the bot starts a packet every 2.0 s (`scheduler.py` `TX_SPACING`, `radio.py` `TX_GAP_S`), measured from the send command, not from the end of the transmission. A full packet is on the air until 0.6 s and ABBA's copy until 1.2 s. The next repeaters wait a random 0 to 2.5 airtimes (`simple_repeater/MyMesh.cpp:675`, default `tx_delay_factor` 0.5) and are sending between about 1.2 and 3.3 s. ABBA's copy of the second packet leaves at about 2.6 s, while the repeaters that should receive it are transmitting.

### 5.2 Spacing (`floodsim.py`, a SIMULATION)

45 random repeaters, firmware delays, half duplex, listen before talk. Capture and loss were chosen beforehand, not fitted. At 2 s it gives a packet reach about half that of a lone packet and 45 % of packets dead at the first repeater. The measured figures are 41 % and 44 % (20 of 45).

| Spacing, 8 full packets | packet reach | dead at first repeater | all or all but one arrive | answer takes |
|---|---|---|---|---|
| 2 s (today) | 0.51 | 47 % | 1 % | 16 s |
| 4 s | 0.65 | 32 % | 8 % | 32 s |
| 6 s | 0.86 | 12 % | 69 % | 48 s |
| 8 s | 0.93 | 5 % | 91 % | 64 s |

(400 runs.) With capture at 0.2 / 0.8 the 2 s reach is 0.43 / 0.71 and the 6 s reach 0.83 / 0.92. The direction holds; the exact figures are not predictions.

**Proposal D-1.** Space packets of one answer by the airtime of the last one, about 10 x: 6 s after a full packet, 2 s after a small one. No extra airtime. Costs: an 8-packet answer takes 48 s, and `_tx_lock` holds the radio for the whole batch, so a tornado warning would wait up to 48 s (16 s today). Release the lock between packets for life-safety warnings; spec 2.4 says batches never interleave and must change. Clients assemble by `group`, so interleaving does not confuse them. Test it live first: alternate 2 s and 6 s for a week and compare `observed_repeats`.

### 5.3 Repair (`fec.py`)

Chance the whole answer arrives, independent losses, plain / with one parity packet:

| N | p = 0.60 | p = 0.82 | p = 0.95 |
|---|---|---|---|
| 3 | 0.22 / 0.48 | 0.55 / 0.85 | 0.86 / 0.99 |
| 5 | 0.08 / 0.23 | 0.37 / 0.70 | 0.77 / 0.97 |
| 8 | 0.02 / 0.07 | 0.20 / 0.50 | 0.66 / 0.93 |

0.82 is the mean reach of a lone answer over the 20 best-case observers; real losses are not independent (some places always hear the bot), so these are pessimistic.

`>part` costs 214 ms for the request plus 582 ms a missing packet. Expected repair for one listener at N = 8, p = 0.82: 1,008 ms with `>part` alone, 1,356 ms with parity then `>part`; the listener asks 80 % against 50 % of the time. Parity costs airtime at every p tried and buys fewer taps.

At the bot's own repeater, the eight real answers lost [2,3,2,2,3,1,3,2] packets the first time and [1,1,1,1,1,0,1,0] after resends.

The prototype: type 12, `seq bot type group total xor_len xor(tails)`, at most 156 B; 2,000/2,000 random Text and Area sweep answers rebuilt after one loss. Old clients ignore type 12 and their gap detection still counts its `seq` (`WeatherStateReducer.swift` advances `lastSeq` before the switch; the JS port the same). **Not recommended now**: fix the spacing, measure, then decide. `fec.py` in the bot is the v4 version and nothing calls it. Interleaving buys nothing: a lost packet is lost whole.

## 6. Limits (`budgets.py`)

The brief's figures (60 answers an hour, 5 s a sender) are the old ones. Code and spec 14.4 both say 240 and 2 s since October.

| Limit | Value | Busiest hour in 4.2 days |
|---|---|---|
| Answer packets an hour | 240 | 25 |
| Scheduled packets an hour | 120 | 9 |
| Resends an hour | 30 | 11 |
| One request a sender | 2 s | closest two 4.3 s apart |

No refusal, no ceiling, no cooldown in the log. Bot airtime in its busiest hour 16.6 s (0.46 %). Over 100 days: 1,010 requests, 48 dropped (reasons not kept). At the limits, 240 full packets an hour is 140 s of bot airtime, times every repeater. The limits are safety stops, and lowering them would save nothing today. Keep them; if anything, count airtime instead of packets, because a 6-byte refusal and a 157-byte chunk count the same.

### Two rules that lose answers

- **D-2, the app's resend is swallowed.** The app resends at 10 s (`WeatherService.swift:278`, spec 19.2). The bot ignores a copy until 12 s after the answer finished (`main.py:769`, spec 11), so a resend helps only when the request itself was lost. Of three resends with the same timestamp, two got nothing ("went out 9 s ago", 23 Dec 14:38:02 and 17:38:48). At 17:38 one observer had heard the answer. Set `APP_COPY_GAP_S` to about 7.
- **D-3, a lost radar tile cannot be had again for 5 minutes** (`broadcaster.py` `_radar_answer`, spec 13.4). A copy is built afresh and refused with reason 4, which tells the phone it already has the picture. Loops have the same hole, and `>part` does not cover them. Allow the same tile again after 30 s, as `>part` does. From the code; no case in the log.

## 7. Sequence, bot id, version

- `seq` wraps every 2.8 days at today's rate, in 43 minutes at both ceilings. A `>part` group lives 10 minutes, so it cannot be ambiguous within the budgets. No change needed.
- A bot id is self-asserted. Two bytes are enough against accident, nothing against forgery.
- No message says which protocol version a bot speaks. An app that only knows 0xFF10 would see a v6 bot as silence. **D-6**: one byte after the runs in Coverage: 39 to 40 B, same 3 blocks. The Python and JS decoders give the same result with a trailing byte (`tolerate.mjs`); the Swift decoder reads by count and does not check the end (`MeshWXDecoder.swift:349`; read, not run). A Coverage of exactly 157 B would have to drop a run.
- A clean break should be a new `data_type`: old clients ignore it whole. Sending both during a change doubles the schedule, about 35 s a day at the bot.

## 8. Code that can go (`deadcode.py`)

Name-based reachability, which errs towards "alive":

| File | Lines | In functions nothing reaches |
|---|---|---|
| `protocol/meshwx.py` | 1,784 | 1,275 (50 of 53 functions; the 3 "live" ones are `V4SequenceCounter` methods with common names) |
| `protocol/encoders.py` | 2,086 | 1,513 (all but `parse_metar`, `metar_observed_at`, `_extract_now_body`) |
| `protocol/fec.py` | 177 | 129, all of it; its only importer is the dead `encode_afd_fec` (`encoders.py:1340`) |
| `core/services.py` | 790 | 46 (the `to_bytes` helpers, `nowcast_for`) |
| `protocol/warnings.py` | 869 | 44 (`warnings_to_binary`, `_vtec_key`) |

About 3,000 lines. Still needed from `meshwx.py`: the constants `warnings.py:37` imports and `REGIONS` (`coverage.py:22`). Tests to delete with it: `test_meshwx_protocol.py` (670 lines), `test_encoders.py` (139), parts of `test_pfm.py` and `test_core.py`. `settings.meshwx_refresh_cooldown` (`config.py:309`) is read nowhere. `bridge.py` is live.

## 9. MeshCore

- **Region scope.** 4 more raw bytes, +2.7 % a transmission on real sizes. The gain is every repeater outside the region: the listed paths name 96 different repeaters and run to 28 hops, though CoreScope's summary keeps only 4 paths a packet. That is by far the largest airtime lever in this layer, but it needs the Austin operators to agree on a region, and `Nationwide_Design_Review.md:74` says there was none. The bot has no `MCW_FLOOD_SCOPE`. Not measured: how many repeaters would stop forwarding.
- **Registered `data_type`.** `docs/number_allocations.md` in the firmware tree reserves FF00-FFFF for development and asks published projects to register. Changing the number breaks every shipped app, so take it with a v6.
- **Path hash size.** 2 bytes a hop is about 6 ms a hop. Going to 1 would save about 1 % and lose the paths used above.
- Not verified: firmware and `txdelay` of the Austin repeaters, and the bot radio's firmware version.
