# Verification of "Radar over time: loops and repeated pushes"

Everything the reviewer printed reproduces: the eight saved outputs are identical, byte for byte. I rebuilt the tiles from the GIFs, refitted the tables and re-ran every script (`bound.py` moved by 0.1 B in one figure). The airtime gains hold. Three framings do not: what RL-5 costs, one reason given for RL-8, and the size of RL-9.

## Verdicts

| Id | Verdict | In one line |
|---|---|---|
| RL-1 | confirmed | -59% (5 pictures); -65% on the days not used; -50 to -55% busy. The picture cost is larger than stated |
| RL-2 | confirmed | -56%; -67% with the split reversed; busy -42% and -55% |
| RL-3 | confirmed | Temporal gain alone is 2 to 4 points of loop airtime |
| RL-4 | confirmed | -3 to -4% on the live pushes |
| RL-5 | corrected | +18%, not +8%, on a push that has a picture to carry. Not worth recommending |
| RL-6 | confirmed | The phone's own vector also makes 10 to 14% of tiles worse |
| RL-7 | confirmed | -20% / -26% |
| RL-8 | corrected | The 5-minute defect is real. A spent budget cannot cut a loop part-way |
| RL-9 | corrected | Real, but 5 of the 7 live loops held 5 pictures; the proposed fix would hide lost packets |

## RL-1, rebuilt (`verify.py`)

My own builder, and a decoder that starts from the finished packet only and finds the tail itself. Times and grids round-trip on 8,137 loops.

| Set | n | Today | RL-1 | |
|---|---|---|---|---|
| 5 pictures, 12-23/24 | 555 | 1,715 ms | 708 ms, 1.57 packets | -59% |
| 5 pictures, 12-21/22 (not used by the reviewer) | 1,470 | 1,551 | 547, 1.27 | -65% |
| Busy, 12-23/24 | 226 | 2,175 | 1,079 | -50% |
| Busy, 12-21/22 | 237 | 2,209 | 984 | -55% |
| All loops of 3+, 12-23/24 | 3,381 | 1,284 | 609 | -53% |
| Phone already holds the newest and the -30 min picture | 555 | 1,032 | 529 | -49% |
| Live tiles, Nov to 20 Dec, 3 pictures 30 min apart | 153 | | 612 | -47% |

- Every product gains 54 to 70%. No loop got dearer; the worst still saves 9%.
- The same tail with the tier 2 or tier 3 coder gives -63% or -67% (busy -57% or -62%). The reviewer did not measure this.
- The flags nibble is full (coarse, partial, two source bits), so nothing can announce a tail. Add a format byte in front of it: -58.5% instead of -58.7% (`extra2.py`).
- **What the 16x16 pictures cost.** Each cell is the highest of four, so older pictures draw 1.3 to 1.5 times the real rain area and 1.6 to 2.1 times the real area at level 2 and up. Agreement with the 32x32 picture is .63 to .71 (CSI). Rain then appears to shrink when the loop reaches its last, fine picture; the bottom row of the reviewer's sheet shows it.
- At equal detail, tier 1 packing gives only -27%, and -6% busy. Much of RL-1 is bought with detail.
- Old clients: 300 real RL-1 packets decode the same with and without the tail in the Swift decoder (compiled from a copy) and in the web decoder. This closes the reviewer's "read, not run". Swift `MeshWXDecoder.swift:526`, JS `decodeRadar`.

## RL-2, split reversed (`rev/`)

Fitted on 12-23/24, tested on 12-21/22, 5 pictures, all 32x32: tier 3 -67% (n = 1,470), busy -55% (n = 237); tier 2 -57% and -39%. The numbers are not a product of the split.

On live tiles from November to 20 December (179 three-picture loops, same detail as sent) tier 3 gives -53%, tier 2 -41%, tier 1 -16%. The still coder keeps its edge there: tier 2 -32%, tier 3 -46% of payload bytes. All of this is still the cool season.

## RL-5, corrected (`push2.py`)

The +8% averages in the 52% of corpus pushes that had no picture in between, because the corpus has gaps. On the 768 pushes that had one, 350 -> 413 ms: **+18%**, carried 65%. At 16x16: +15%, carried 88%.

A live bot has a picture in between nearly every time. At about 63 ms a push, the 621 logged pushes would have cost about 39 s more. All 7 loop answers in the log together cost 9.9 s.

## RL-8 and RL-9

- `broadcaster.py:411` and spec 13.5 step 3 are as described.
- The hourly budget is checked once, before the answer is built (`broadcaster.py:246`); a loop that starts is sent whole. Newest first still helps against a lost packet, not against a spent budget.
- The window is shared with the scheduled push (`broadcaster.py:193`). A phone that arrives and asks for a loop within 5 minutes of a push gets a loop **without the newest picture**. The push is every 30 minutes, so that is about one ask in six.
- The loss model gives every packet the same loss. In the journal, sends of 94 bytes and up had no echo even after the resend in 5.3% of cases (n = 113), against 0.9% for shorter ones (n = 223). That is 6 and 2 events, so it is only a hint, but it points against long packed packets (`loss_size.py`).
- Live loops: 5 of 7 reached 5 pictures counting the ones already held, one 4, one 3 (`extra2.py`). The corpus figure of 32% overstates the problem.
- RL-9's fix ("treat what the bot sent as the whole hour") cannot tell a short loop from a lost packet, because nothing on the wire says how many pictures were sent. A count is needed; the RL-1 tail or its format byte has room for one.

## Framing

- "7 loops in 91 days against 621 scheduled tiles": loops have existed for 81 days and the logged pushes span 53 days. By airtime: pushes 226 s, single requests 38 s, loops 9.9 s.
- The loop saving is therefore about 6 s of the 274 s of radar airtime in the log.

## Reproduce

From `prototypes/radar-loop-verify/`:

```
./runall.sh     # the reviewer's scripts, from the GIFs up; compare out/ with ../radar-loop/out/
./extra.sh      # verify, livelog, push2, motion2, and the reversed split
../radar-loop/.venv/bin/python extra2.py
../radar-loop/.venv/bin/python loss_size.py
../radar-loop/.venv/bin/python dump.py && ./swiftcheck/check tail_real.json
node js_check.mjs "/Users/digitaino/DigitainoMesh & meshwx/meshwx" tail_real.json
```

`swiftcheck/` is a copy of the app's MeshWX sources with `Bundle.module` changed to `Bundle.main`, built with `swiftc -swift-version 6 *.swift`.

`bound.py` was re-run separately (`out/bound.txt`): 28.9 B against 29.6 B for tier 3, and 28.6 B with a second reference frame (reviewer: 28.5).
