# Verification of the alerts layer review

Every script of the reviewer was copied to `prototypes/alerts-verify/`, the replay was rebuilt from the corpus (3,017 products, 2,815 sends),
and all printed numbers reproduced exactly. New checks are `v1.py` to `v6.py` and `v5x.py`. Run with `./run.sh <script>` after `./run.sh sim.py`.
Airtime is one transmission by the bot (`tools/airtime.py`).

## What changed after checking

| Finding | Verdict | Correction |
|---|---|---|
| AL-1 | corrected | -25% is the outbreak day only. 12-22: -16.7% (n=715). Whole 48 h: -22.3%, or -20.9% with Cancels. Circles: -25.5% before batching |
| AL-2 | corrected | Coding holds. The multi-state examples are the storm states; over every state, 338 to 238 ms and 1.06 to 1.00 packets. 12-22 national: -46%, uncut |
| AL-2b | confirmed | Reverse split keeps the order of S1, S2, S3 |
| AL-3 | corrected | Saving holds (124 updates, 30.4 s, 4.5%) only if the past start is dropped from the stored fingerprint too. Dropped from the new one alone, updates rise from 816 to 996 |
| AL-4 | confirmed | |
| AL-5 | corrected | Only additive when the nibbles are left off any list over 22 entries. Clients read a list under 24 as complete and would end the warnings that were cut |
| AL-6 | corrected | Needs a send when the configuration changes: a phone that holds a statement never asks again |
| AL-7, AL-8, AL-10 | confirmed | AL-8 reverse split: T2 -18.8%, T3 -23.2%, against T1 -16.7% on the same day |
| AL-9 | confirmed | A decoder now exists (`v5x.py`): 816 round trips, no mismatch, same sizes |
| AL-D1 | corrected | Worse than reported: a Connecticut bot would not send a county-only watch at all |
| AL-D2 | confirmed | Replayed: 66 more updates, 21.1 s, +3.1% of Warning and Cancel airtime |
| AL-D3, AL-D4 | confirmed | |

## Details

- **AL-1 losslessness.** T1 decodes to the same fields as the v5 packet itself for all 2,107 sends (`v1.py`), apart from 9 where v5 had cut the area list.
  The batch leaves out the per-warning update and source flags; adding 3 bits each changes 258 to 259 ms.
  Batching helps broadcasts only when two or more warnings go out together: 60 of 320 ticks (685 to 322 ms). The other 260 gain nothing from it.
  The `>w` figures count every area under an alert once. That is not demand: most `>w` requests in the live journal got a 6-byte Not available.
- **AL-2.** The nine snapshots are 3 h apart in one weather situation. All 25 hourly ones from 12-23 give the same (6.9 packets, 3,791 ms, -19%).
  With advisories a complete S1 sweep costs 37% more airtime than today's cut one. S1 drops areas the bundle lacks (about 4 per national sweep).
  Spec 2.2 (line 221) says types 12 to 15 are for third parties and a bot never sends them, so that promise must change. An older bot answers an unknown
  request word with Not available, so the app needs a second request.
- **AL-2b.** S3 also needs a 51,750-entry neighbour table in the bundle.
- **AL-D1.** `counties_within_radius` gives Hartford and New Haven only CTC110 to CTC190. `_in_coverage` is then false for a watch naming CTC001 to CTC015 (`v4.py`).
  The corpus has no such watch; the only old codes seen are in FL.W products.
- **Scale.** The live journal (4.1 days) has two area sweeps, one national and one of Texas.

## Not checked

The Swift and JS decoders were read, not run. No summer or hurricane data exists in the corpus.
