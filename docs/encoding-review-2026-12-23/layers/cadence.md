# Cadence: what WX-AUS puts on the air, and why

Reproduce everything: `encoding-review/prototypes/cadence/run_all.sh` (about 4 minutes, read-only on the corpus and repos).
Single results: `radar-audit/.venv/bin/python -B prototypes/cadence/<script>.py` from `encoding-review/`; run `ledger.py` first, the others read its `ledger.json`.

## 0. Limits of the data

- **The journal holds 101.2 hours (4.22 days), not 12 days**: 2026-12-19 16:42 to 12-23 21:52. From 12-11 to 12-19 only six systemd lines survive. All per-day figures below are this window / 4.22.
- The window had one warning-active day (two tornado/severe watches, no tornado, severe or flash flood warning). A severe outbreak is not measured.
- All 44 app requests came from **one phone, the owner's**. App usage by other people is not measured here; listeners who never ask are invisible in every log.
- Text replies: lengths from traffic_recent.json, sender name taken as `WX-AUS`.
- Airtime is `tools/airtime.py`. Checked against the bot's own echo times: the time to hear ABBA's copy is within 3 % of two modelled transmissions at every size (1 block 345 vs 335 ms, n=32; 10 blocks 1185 vs 1175 ms, n=104; fastest decile). (`ledger.py`)

## 1. Ledger (measured, resends included) - `ledger.py`

468 transmissions, 38,133 B, 2,713 blocks, 181.1 s in 101.2 h = **43.0 s a day at the transmitter, 0.050 % duty**.

| Consumer | Packets | of which resends | Bytes | Seconds | Share | s/day |
|---|---|---|---|---|---|---|
| Observations, hourly | 116 | 15 | 16,895 | 67.0 | 37.0 % | 15.9 |
| Radar pushes | 94 | 8 | 5,125 | 28.6 | 15.8 % | 6.8 |
| `>afd` (3 requests) | 30 | 6 | 4,588 | 17.2 | 9.5 % | 4.1 |
| Forecast, 3-hourly | 36 | 2 | 1,692 | 11.0 | 6.1 % | 2.6 |
| Plain-text chat replies | 25 | 6 | 2,136 | 10.5 | 5.8 % | 2.5 |
| Coverage, 3-hourly | 36 | 2 | 1,404 | 9.2 | 5.1 % | 2.2 |
| Digest | 42 | 6 | 594 | 7.9 | 4.3 % | 1.9 |
| `>wmap` (2) | 13 | 4 | 1,895 | 7.3 | 4.0 % | 1.7 |
| `>radar` | 16 | 4 | 940 | 4.9 | 2.7 % | 1.2 |
| `>w` | 17 | 6 | 544 | 4.2 | 2.3 % | 1.0 |
| Warnings and cancels | 14 | 0 | 576 | 3.7 | 2.1 % | 0.9 |
| `>part` `>o` `>d` `>f` | 29 | 6 | 1,744 | 9.5 | 5.3 % | 2.3 |

- Unasked 70.3 % (30.2 s/day), asked 29.7 % (12.7 s/day). **Resends 14.5 %** (65 packets, 26.3 s).
- By day (s): 12-20 37.8, 12-21 26.0, 12-22 49.6, 12-23 56.1 (to 21:52). Asked traffic makes the difference: 0.2 s on 12-21, 29.8 s on 12-23.
- Adverts: none in the window (section 7).
- Requests' own airtime at the phones: 44 datagrams, 9.8 s, 224 ms each; not in the 43.0.
- Radar was wetter than usual here. Over 54 days (10-31 to 12-23) pushes cost 4.2 s per calendar day before resends.

### Flood multiplier

- Every echo came through **one repeater, ABBA** (alone, or as the last hop into the bot). Nothing the bot sends gets out unless ABBA hears it.
- CoreScope: when a packet was repeated, 2 to 22 observers heard a repeat (median 17, n=63 packets).
- The log keeps at most 4 paths per packet; those alone name 4 to 34 different repeaters (median 5, n=38), 96 across all. Longest path 28 hops.
- **Range: 6x (proven floor: bot + 5) to 35x (most seen on one packet). 20x is a working estimate, not a measurement**; observers are not all repeaters.
- Mesh airtime today: 4.3 / **14.3** / 25.1 minutes a day at 6x / 20x / 35x, summed over all transmitters. Path bytes on later hops (2 per hop) are not included.

## 2. Did the content change? - `replay.py`, `ledger.py`

`replay.py` rebuilds each send with the bot's own builders from the corpus as it stood at that minute (12-22 03Z to 12-23 end). It reproduces the live sizes on 45 of 45 observation batches and 14 of 14 forecasts. pyiem was not needed. Text files' mtimes are 0.1 min (median) after the filename stamp, so the stamp is a fair arrival time for text (it is not for radar, section 3).

| Job | Sends | Changed since the one before | s/day |
|---|---|---|---|
| Coverage | 34 | 0 (configuration; 39 B every time) | 2.2 |
| Forecast | 14 replayed | 6 of 13 a new issuance, **4 of 13 different numbers** | 2.6 |
| Digest | 36 | list changed in 11 of 35 (from sizes and the warning log) | 1.9 |
| Observations | 45 replayed | **97 % of station slots a new report**; 52 % a change a person would notice (3 F, 8 mph, sky or 3 mi); 3 % identical | 15.9 |
| Warnings | 14 | all, by design | 0.9 |
| Radar | 508 pairs | all; median 36 of the 272 cells within 120 km of home | 6.8 |

The home forecast is issued 3.5 times a day (7 arrivals in 48 h, 4 number changes).

### What slowing each costs a phone that just joined

| Change | Saves, s/day | Mean wait for a passive phone | What asking costs instead | Joiners a day that cancel the saving |
|---|---|---|---|---|
| Coverage once a day | 1.9 | 1.5 h -> 12 h | `>cov` 214 + 254 ms | about 4 |
| Forecast on issuance | 1.5 | 1.5 h -> about 3.5 h | `>f` 254 + 306 ms | about 3 |
| Digest every 6 h | about 0.8 | 1.5 h -> 3 h; every client then calls the list stale at 3 h 15 (WeatherAlerts.swift:405) and asks | `>d` 214 + 162 ms | about 2: **not worth it** |
| Observations every 2 h | 7.9 | 0.5 h -> 1 h; readings go stale at 70 min (WeatherScreenSnapshot.swift:451) | `>o` 214 + 582 ms, more than the 582 ms saved | one ask per dropped batch: **not worth it** |

The iOS app already asks `>cov` once per visit when it holds no statement, so the coverage wait is not felt by that app.

## 3. Radar pushes - `radar_pushes.py`

- 621 pushes on 26 wet days of 54: median 24 per wet day, at most 48; 11.5 per calendar day. Median 69 B, p90 128, max 157; mean 364 ms; 8.7 s per wet day, worst day 20.4 s.
- The picture really moves: between pushes 30 minutes apart a median 120 of 1,024 cells change, 71 % of the wet area. No two consecutive pushes were the same near home, so "send only if changed" saves little: at 10 changed cells 565 of 621 still go.

| Rule | Tiles | s per calendar day |
|---|---|---|
| Today | 621 | 4.2 |
| Changed 20+ cells near home, or 3 h | 487 | 3.5 |
| 10+ wet cells near home | 429 | 3.2 |
| Moderate or heavier near home (`min_level` 2) | 401 | 3.0 |
| Hourly | 282 | 1.9 |

- **Pushed pictures are older than they need be.** On 40 pushes whose GIF is in the corpus: picture taken to file on disk 13 min (median), then **9 more minutes (p90 25) waiting for the 30-minute timer**; 22 min old when sent. Cause: the interval counts from the last send, not from the picture (scheduler.py:307, 462), and pictures come every 15 minutes on their own phase. Spec 15 promises a new picture within a minute.
- **Used or not?** Cannot be told: nothing reports a listener. 10 of the 26 wet days had any `>radar` tile holding home. Of 26 such asked tiles, 14 went out less than 30 min after a push, from at least two askers: 9 at zoom 0 (finer than the zoom 1 push), 5 one zoom 2 loop. So people who had just been sent a push still asked, for more detail or for motion.

## 4. Asked traffic - `asked.py`

- App: 41 distinct requests plus resent copies in 4.2 days, 33 of the 44 datagrams on 12-23. `>w` 9, `>radar` 9, `>d` 8, `>o` 7, `>f` 5, `>afd` 3, `>wmap` 2, `>part` 1. 27 of 44 heard directly.
- Text: 19 commands from 6 people (13 from one), conversation left out. Long run (traffic_stats.json, 100 days): 10 requests a day of all kinds.
- **Refusals: none.** No hourly budget, 2-second, sweep, radar-window or ceiling refusal in the journal. Busiest clock hour 34 packets; busiest scheduled hour 9 of the 120 allowed. The budgets never bind. What the app refused itself (5 s spacing, 5-minute reuse) is not logged anywhere the bot can see.
- **Repeats of a recent broadcast**: 21 requests were of a kind and place the schedule also sends. Two came within 10 minutes of that broadcast, both radar at another zoom. The rest were 15 to 171 min after (radar: up to 16 h, dry). A bot- or phone-side "you just heard it" rule would have saved nothing here.
- **People retype when the answer is lost.** Five text commands were typed again within 2 minutes, all by one person 4 to 12 hops away. In three the first answer was not repeated on its first send; in the other two only one observer ever reported the repeat. n=5, one listener.

## 5. Lost packets - `batchloss.py`

| | Needed a resend (no repeat heard in 8 s) |
|---|---|
| Sent alone | 41 of 339 = 12 % |
| Inside a multi-packet answer | 18 of 45 = **40 %** (Fisher p = 1e-5; only 8 answers, so packets are not independent) |

**Six of the eight multi-packet answers still had a packet nobody repeated after its resend.** Loss does not follow length for single packets (1-3 blocks 14 %, 10 blocks 13 %).

Likely cause, not proven: packets leave 2 s apart (`TX_SPACING`, scheduler.py:49) while ABBA is still repeating the one before, or the next hops are; a full packet is 582 ms per hop. Test before changing anything else: raise the spacing to 5-6 s for batches and compare. An 8-packet AFD would take 40 s instead of 16.

## 6. Scenarios - `scenarios.py` (the measured ledger replayed under a changed rule)

| Scenario | s/day | Change | Mesh min/day at 6x / 20x / 35x |
|---|---|---|---|
| Today | 43.0 | | 4.3 / 14.3 / 25.1 |
| Coverage daily and on change | 41.1 | -4.4 % | 4.1 / 13.7 / 23.9 |
| Forecast every 6 h (spec default) | 41.6 | -3.0 % | 4.2 / 13.9 / 24.3 |
| Forecast on new issuance | 41.5 | -3.4 % | 4.1 / 13.8 / 24.2 |
| Radar hourly while wet | 39.2 | -8.6 % | 3.9 / 13.1 / 22.9 |
| Radar at moderate or heavier only | 41.0 | -4.5 % | 4.1 / 13.7 / 23.9 |
| Radar off | 36.2 | -15.8 % | 3.6 / 12.1 / 21.1 |
| Batches lose no more than singles | 41.7 | -2.9 % | 4.2 / 13.9 / 24.3 |
| No resend ever needed (bound) | 36.7 | -14.5 % | 3.7 / 12.2 / 21.4 |
| Every body 10 % smaller | 40.7 | -5.3 % | 4.1 / 13.6 / 23.7 |
| Every body 20 % smaller | 38.4 | -10.7 % | 3.8 / 12.8 / 22.4 |
| Every body 30 % smaller | 35.5 | -17.4 % | 3.5 / 11.8 / 20.7 |
| Every body 50 % smaller | 30.4 | -29.1 % | 3.0 / 10.1 / 17.8 |
| Only observations 30 % smaller | 39.1 | -9.0 % | 3.9 / 13.0 / 22.8 |
| Only radar 30 % smaller | 42.0 | -2.2 % | 4.2 / 14.0 / 24.5 |

The "x % smaller" rows are assumptions about other layers' results; this review did not build those encodings. They do honour the block thresholds. Bot-only changes that cost nobody anything (coverage daily + forecast on issuance) come to about 39.6 s, -8 %; with the batch loss fixed about 38.3, -11 %; with observations 30 % smaller as well about 34.4, -20 % (sums of the rows).

**Batching.** One 157 B packet carries 270 B/s; two of 77 B cost 693 ms against 582; four of 45 B 1,018. Observations as one packet 582 ms, as two of six stations 796. Forecast + coverage + digest apart are 774 ms, in one packet 439; once coverage is daily and the forecast follows the issuance they rarely go out together, so a bundle type is not worth inventing.

## 7. Where encoding cannot help, and where only encoding can

- **42 % of MeshWX airtime is first blocks**: 17 s/day would remain if every body were empty. A 1 % byte saving is about a 0.6 % airtime saving.
- Coverage, digest, forecast (6.7 s/day together): cadence territory. The digest is already one block.
- **Observations: encoding territory.** The biggest consumer; every batch is new, and slowing it makes phones ask. 6 B fewer saves the next block.
- Radar: mixed. Hourly pushes save four times what a 30 % smaller tile would, but he wants more radar, not less. Smaller tiles are better spent on finer cells at the same cost.
- Header: 4 -> 3 bytes saves 0.1 % of airtime, 4 -> 2 saves 1.5 %. Not a reason to break the format.

## 8. Proposals

| Id | Change | Wire | Cost |
|---|---|---|---|
| CAD-1 | Coverage daily and on change | none (config allows 1440 min today; "on change" is new bot code) | spec 15 one line |
| CAD-2 | Forecast when a new one is issued, checked every few minutes, 12 h at most apart | none | bot: a small job mode; spec 15 |
| CAD-3 | Observations on a fixed minute, about :05, plus a per-bot offset of a few minutes | none | bot: `_due` by clock slot |
| CAD-4 | Radar interval counted from the picture's time | none | bot: radar runs every minute, sends when `taken` >= last + interval - 5 min |
| CAD-5 | Wider spacing inside multi-packet answers, as a trial | none | bot: one constant; clients' reassembly windows are minutes |
| CAD-6 | Keep digest at 3 h and observations hourly | none | none |

CAD-3 evidence: the job drifts 16 s per run (mean gap 3,616 s), so it walks round the hour in about 9 days. Mean age of a reading when sent is 12 min at :00, 14 at :04, 42 at :52; 28 averaged over all phases. No airtime either way. From :42 to :57, where the live job sat 12-19 to 12-21, the phone got readings 34 to 42 min old.

## 9. Defects and discrepancies

1. Interval timers drift and ignore when data arrives: scheduler.py:307 (`_due`), :462 (`_last_run = now`). Effects: CAD-3, CAD-4.
2. `radar_audit.jsonl`'s `received` is the stamp in the file name (radar/picture.py:135), not when the bot got the file; equal on 621 of 621 lines. The files' own mtimes are later: median 7.6 min for the Southern Plains picture (n=232). Anything computed from `received` understates delay.
3. No advert in 101 h although the default is every 6 h (config.py:214, radio.py:1334); the saved record says the last was 12-12 17:17, at the restart. Either the Pi's setting is long or the loop is not running; the copied data cannot tell which. New phones find the bot by its advert.
4. WX-AUS sends the forecast every 3 h; spec 15 and the code default say 6. Configuration, not a bug.
5. On 12-20 and 12-23 a client asked `>w TXZ192` and `>w TXC453` (Travis County, inside the bot's own area) in one update and got two "no data" refusals. Spec 19.1 says to ask by area only outside the bot's area. The second set was addressed to `0xFFFF`, which 19.2 forbids for clients, so this may be a test tool rather than the app; not traced.
