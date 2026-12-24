# Radar across time: loops and the scheduled push

Layer: spec 13.5 and the radar row of section 15. Bot at `5d1fee6`. All sizes are `data` bytes; airtime is one transmission from `tools/airtime.py`.

## Answer

- **A loop is expensive because it is five packets, not because the pictures repeat.** Packing several pictures into one packet, plus a better still coder, cuts a 5-picture loop from 1,701 ms to 645 ms (−62%). Coding each picture against its neighbour is only 3 to 4 points of that.
- **The cheapest large gain needs no new type and no tables.** Send the newest picture as today's type 11 and put the older ones, at 16 x 16, in the bytes after its tree. That is −59% on 5-picture loops and −51% on busy ones, and old clients still show the newest picture. Its price is coarser older pictures.
- **Deltas on the scheduled push are not worth it**: 3 to 4% of airtime, in exchange for pushes a newly arrived phone cannot read.
- **A motion vector is worth using but not sending.** A phone holding two pictures derives one about as good as the bot's.
- **In total airtime, loops are small today.** The log holds 7 loop answers (28 packets) in 91 days, against 621 scheduled tiles (about 226 s). The gain is per loop.

## Data and limits

- 3,343 mosaics (14 calibrated products; Guam excluded) read with the bot's own `read_picture` and `cut_tile`. Tiles are non-overlapping lattice tiles at zoom 0, 1, 2, each cut from the product the bot would choose, plus the live bot's own tiles. The national mosaic is left out of the results.
- Tables and trees were fitted on 12-21/22. Results are for 12-23 to 12-24 03:30Z: 3,415 loops on 300 tiles, 13 products. **That is about one day of winter weather, so the loops are not independent.** Summer convection was not tested.
- A loop counts when it has 3 or more pictures and some picture has 20 or more wet cells. Dry loops are cheap under every scheme.
- **The corpus has gaps.** For the Southern Plains, 232 files arrived in 73 hours (about 290 expected). The corpus has no internet-fill pictures, so its loops are shorter (mean 3.98 pictures) than a live bot's should be. The 5-picture table is the fair one for "a loop costs five packets".
- Every loop packet was built, checked at 157 bytes or less, decoded and compared. The frame-level tables (temporal, still-coder and push deltas) use coded length, not finished packets.
- Schemes are "same detail as today" unless marked: pictures that go coarse today stay coarse.

## Coders

| Tier | Still | Against a reference | Shipped table |
|---|---|---|---|
| T1 | today's quadtree | conditional quadtree (`0` = square unchanged) | none |
| T2 | 6-cell context gives a ranking of the levels; Rice-coded runs | the same, 3 of the 6 cells from the reference, optional motion vector | about 8 KB |
| T3 | arithmetic coder, probabilities from small fixed trees (integers only) | the same with 13 reference cells, optional motion vector | about 7 KB |

## 1. What time alone buys (`temporal.py`)

Mean payload bytes of one frame, same coder with and without the reference. T2 and T3 include the motion vector.

| Zoom, lag | n | T1 | T2 | T3 |
|---|---|---|---|---|
| z0, 15 min | 2,399 | 76.0 → 70.7 (−7%) | 48.8 → 44.6 (−9%) | 37.3 → 33.3 (−11%) |
| z0, 30 min | 2,529 | 78.3 → 74.9 (−4%) | 50.4 → 48.5 (−4%) | 38.5 → 36.7 (−5%) |
| z1, 15 min | 971 | 71.2 → 63.0 (−12%) | 48.4 → 41.6 (−14%) | 37.6 → 31.3 (−17%) |
| z1, 30 min | 994 | 74.5 → 70.0 (−6%) | 50.6 → 46.0 (−9%) | 39.4 → 35.5 (−10%) |
| z2, 15 min | 256 | 51.7 → 39.1 (−24%) | 35.6 → 28.5 (−20%) | 27.1 → 20.2 (−25%) |
| z2, 30 min | 254 | 53.0 → 45.3 (−15%) | 36.4 → 30.9 (−15%) | 27.8 → 22.8 (−18%) |

An XOR of two frames through today's quadtree gains 0 to 3%. The still coder alone gives −31 to −36% (T2) and −47 to −51% (T3).

**This is close to the limit for this kind of context.** Gradient boosting on the same cells, too large to ship, reaches 28.9 B where T3 reaches 29.6 B. A second reference frame takes it to 28.5 B (`bound.py`, 600 frames).

## 2. Loops (`loops.py`, `report5.py`, `decompose.py`)

5-picture loops, n = 549:

| Scheme | Packets | 1 / ≤2 / ≤3 packets | Bytes | ms | vs today |
|---|---|---|---|---|---|
| **Today** | 5.00 | 0 / 0 / 0% | 332 | 1,701 | |
| No wire change: older pictures sent coarse | 5.00 | 0 / 0 / 0% | 212 | 1,356 | −20% |
| T3 still coder, one packet per picture (estimated) | 5.00 | 0 / 0 / 0% | 198 | 1,333 | −22% |
| T1 tail in type 11, 32x32 | 2.70 | 37 / 56 / 65% | 291 | 1,248 | −27% |
| **T1 tail in type 11, older 16x16** | 1.56 | 57 / 87 / 100% | 161 | 698 | **−59%** |
| T1 packed, no temporal / with | 2.71 / 2.55 | 37 / 56 / 71% (with) | 307 / 290 | 1,290 / 1,220 | −24 / −28% |
| T2 packed, no temporal / with | 1.96 / 1.85 | 51 / 77 / 90% (with) | 207 / 196 | 889 / 843 | −48 / −50% |
| T3 packed, no temporal / with | 1.59 / 1.49 | 62 / 90 / 99% (with) | 158 / 146 | 694 / 645 | −59 / −62% |
| T2 packed, every picture 32x32 | 2.09 | 51 / 71 / 82% | 225 | 964 | −43% |
| **T3 packed, every picture 32x32** | 1.72 | 61 / 81 / 92% | 171 | 752 | **−56%** |
| T3 packed, older 16x16 | 1.17 | 83 / 99 / 100% | 96 | 452 | −73% |

Busy 5-picture loops (200 or more wet cells in some picture), n = 223: today 2,174 ms; T1 tail 32x32 −6%; T1 tail older 16x16 −51%; T2 all 32x32 −25%; T3 all 32x32 −42%; T3 older 16x16 −69%.

All 3,415 loops (3.69 pictures, 1,279 ms today): T1 tail 32x32 −23%; T1 tail older 16x16 −53%; T2 all 32x32 −39%; T3 all 32x32 −51%; T3 older 16x16 −68%.

- Letting packet 2 depend on packet 1 saves only 1 to 3 points more. Keep every packet self-contained.
- With T3 every picture fits at 32x32; today 8% go coarse.
- Six real loops from the live log, re-coded from the grids sent (`sheet.py`): 9,046 ms today, T1 6,675, T2 4,594, T3 4,041. The seventh used the withdrawn detail tile and is left out.

## 3. The scheduled push (`pushes.py`)

The 621 logged pushes: mean 75 B, 5.3 blocks, 364 ms; median 20 per wet day (about 7.3 s), busiest day 48. Over 558 consecutive pairs:

| Coder | Still | Delta to the previous push | Star (a key about every 2 h) |
|---|---|---|---|
| T1 | 375 ms | 363 (−3%) | 362 |
| T2 | 316 | 306 (−3%) | 307 |
| T3 | 292 | 280 (−4%) | 283 |

The star column averages all 621 pushes, whose still figures are 368 / 311 / 288. About a quarter of pushes drop a block with a delta.

**Better use of time: carry the picture between two pushes in the tail.** On 1,592 corpus pushes at zoom 1, this adds 8% airtime (362 → 392 ms) and delivers 65% (T1), 74% (T2) or 81% (T3) of the in-between pictures. The push stays readable alone, by old clients too. Fetching one such picture costs a whole packet plus a request. How many loop requests this would avoid was not measured.

## 4. Loss (`loss.py`)

Journal, 12-11 to 12-23: of 383 channel sends, 59 (15.4%) had no echo from the first send and 15 (3.9%) none after the resend. This is the first hop only, and a missed echo is not always a missed packet; loss at phones is not recorded. The model assumes independent losses. All loops:

| Loss per packet | Today: whole loop first time | T1 tail | T3 packed, 32x32 |
|---|---|---|---|
| 3.9% | 86% | 92% | 94% |
| 10% | 68% | 80% | 86% |
| 15.4% | 54% | 71% | 79% |

- A lost packet now takes several pictures, but the resend is one packet and there are fewer to lose.
- Send newest first. Today it goes last (13.5 step 4), so a cut or a spent budget loses the picture that matters most.
- Repair needs no new syntax: the `HHMM` list already names what is held, and a self-contained answer can be built for whatever is missing.
- If deltas ever cross packets, the packet must name the reference's `taken`, its size (16 or 32) and a check byte. A phone holding the coarse copy of the same minute would otherwise decode garbage silently.

## 5. Motion (`motion_test.py`)

CSI for any precipitation, pooled; 1.0 is perfect.

| | n | Left in place | Phone's own vector | Bot's vector | Best possible shift |
|---|---|---|---|---|---|
| z0 +15 / +30 / +45 | 1,578 / 1,674 / 1,441 | .57 / .49 / .41 | .63 / .56 / .48 | .64 / .58 / .51 | .68 / .63 / .56 |
| z1 | 623 / 632 / 550 | .62 / .54 / .46 | .68 / .62 / .55 | .68 / .62 / .56 | .70 / .65 / .60 |
| z2 | 131 / 132 / 112 | .67 / .58 / .49 | .69 / .63 / .55 | .69 / .63 / .56 | .70 / .65 / .58 |

A tile moved by its vector for 30 minutes at z0 or z1 scores about what an unmoved one scores at 15. It cannot replace real frames: at 45 minutes even the best shift scores .56 to .60. My first version of the bot vector was biased to zero by masked roads and borders; the table is the corrected run. At z0 +15 the bot's vector made 9% of tiles worse by more than .02.

## 6. Proposals

| Id | What | Tier | Work |
|---|---|---|---|
| RL-1 | Older pictures after the tree of a type 11, 16x16, self-contained, newest first | additive, complexity 1 | bot: builder, loop answer, on-air keys. iOS and web: tail decoder of about 80 lines, store several pictures per packet. Spec 13.2, 13.5, vectors. No bundle change |
| RL-2 | A frames packet with the T3 coder (T2 as the simpler choice) for loops, all 32x32 | additive as a new type, or the v6 radar | as RL-1, plus coder and a 7 to 8 KB table in the bundle, bit-exact in three languages |
| RL-3 | In-between picture in the tail of the scheduled push | additive | small after RL-1 |
| RL-4 | Older loop pictures sent as ordinary coarse tiles | no wire change | bot only, but a coarse picture then sits where a fine one could; superseded by RL-1 |
| RL-5 | Client moves the newest tile by its own vector, labelled as an estimate | no wire change | iOS and web only |
| RL-6 | Let a loop request that lists held pictures through the 5-minute window | no wire change | bot, a few lines, and spec 13.5 step 3 |

**Old clients.** Python and JS were run on a type 11 with bytes after the tree and return the same picture; the Swift decoder was read, not run, and stops at the end of the tree. Spec 13.2 says to ignore what follows. A new type is ignored whole, so an old client would see nothing of an RL-2 loop.

**The request must say what the phone can read.** If a bot answered plain `loop` with tails, an old client would get one or two pictures instead of up to five. Use a new word such as `loop2`. Today's bot takes it as part of the place name (checked with `parse_radar_request`), so a new client that gets reason 1 should fall back to `loop`.

**Type number.** Type 12 was a radar detail tile until 2026-10-03, and the live log still holds such packets. Use 13 or later, or confirm no TestFlight build has that decoder.

**Stacking with a better still coder.** The temporal gain adds 3 to 4 points of loop airtime on top. If the still reviewer's coder is adopted, reuse it in the tail and treat the reference frame as optional.

## 7. Defects

1. **A lost loop packet cannot be repaired for 5 minutes.** `broadcaster.py:411` leaves out any picture sent in the last 300 s, even when the request's `HHMM` list shows the phone lacks it. The answer is "not available", reason 4. Spec 13.5 step 3 says the same, so the rule itself is at fault.
2. **Clients go on offering "ask for the rest" when there is no rest.** `WeatherRadar.swift:402` and `web/src/screen/WeatherRadar.js:471` call a loop full only at five pictures. In the corpus the bot's rule finds five for 32% of pictures; internet fill will raise that live. The extra request returns reason 4.
3. **"Some pictures from this hour are missing" can be wrong.** It shows at a step over 20 minutes (`WeatherRadar.swift:396-398`), which happens in 42% of corpus loops where the bot has nothing more to send. Same caveat about fill.

## 8. Reproduce

From `prototypes/radar-loop/`; outputs of the last run are in `out/`. `frames.pkl` and `pics/` come from the first command.

```
"/Users/digitaino/DigitainoMesh & meshwx/radar-audit/.venv/bin/python" build_frames.py   # 6 min
.venv/bin/python train.py          # model.npz, fitted on 12-21/22
.venv/bin/python temporal.py       # section 1
.venv/bin/python bound.py          # section 1, the limit (5 min)
.venv/bin/python loops.py          # section 2, all loops, round trips
.venv/bin/python report5.py        # section 2, 5-picture loops
.venv/bin/python decompose.py      # section 2, where the saving comes from; T1 tail 16x16
.venv/bin/python pushes.py         # section 3
.venv/bin/python loss.py           # section 4, loop lengths
.venv/bin/python motion_test.py    # section 5
.venv/bin/python sheet.py          # live loops re-coded, both sheets
```

Sheets: `sheets/radar-loop/loop_today_vs_packed.png` and `sheets/radar-loop/vector_vs_real.png`.
