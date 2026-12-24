# Radar (type 11) as a single picture

Every number is measured on real tiles with an encoder and a matching decoder unless marked *estimate*. Bytes are
whole MeshWX packets (header and tile fields included). Airtime is one transmission, from `tools/airtime.py`.

## The short version

1. **The quadtree is the weak part.** The same 32 x 32, 3-level pictures, coded with a small probability table shipped
   in the bundle, shrink from a median of 73 to 44 bytes on the 661 fine tiles WX-AUS really sent: 359 to 284 ms each (-21%).
   The 16 x 16 fallback disappears: of 3,383 held-out tiles (sampled to over-represent heavy rain) today's coder overflows on 578, the table coder on 14,
   by at most 24 bytes. Those 14 stay 32 x 32 with a few cells simplified.
2. **Or spend the saving on detail.** For about the airtime of today (301 against 289 ms at zoom 1), one packet can carry the
   finest grid that fits (64, 48 or 32) at 6 levels where possible. Source pixels drawn at the wrong level fall from 3.2% to 2.0%,
   and the mean intensity error over rain from 9.8 to 7.1 dBZ.
3. **Finer cells matter more than more levels.** 64 x 64 removes most of the error; 6 levels removes some, for about 10% more bytes at 32 x 32 and 15 to 25% at 64 x 64.
4. **Complexity past a fixed table buys nothing.** Adaptive coding saves a further 1%; a very heavy model would save about 3% (*estimate*).
5. In heavy widespread rain one packet cannot carry 64 x 64. Two packets can, at about 1.5 to 2 times the airtime of that tile.

**Decide from the pictures**: `sheets/radar-still/1_austin_z1_wettest.png`, `3_austin_z0.png`, `4_line.png`, `5_scattered.png`, `9_wide_z2_moderate.png`.

## What was measured

- 3,837 pictures of the 14 calibrated products (12-21 to 12-24, plus `radar-audit/corpus`, September) decoded with the bot's `read_picture`; none unreadable.
- Lattice tiles cut as the bot cuts them, from the product the bot would choose. The cutter was checked: at 3 levels its pixel levels equal
  the bot's on every picture, and the prototype quadtree equals `v5._radar_pack` byte for byte on every tile tried.
- Tables fitted on 12-21/22 only. Reported on 12-23/24 (3,383 tiles), and on September (1,485) as an out-of-season check.
- Tiles were sampled evenly over four wetness classes; "all wet tiles" figures are weighted back to how often each class really occurs.
  "Busy" = more than 200 of the 1,024 cells wet.
- **wrong** = share of visible source pixels drawn at the wrong one of none/20/35/50 dBZ. **dBZ err** = mean error over pixels that are wet or drawn wet.
- Pixels hidden by map lines cannot be scored, by anyone.
- Six levels = 20, 30, 35, 45, 50, 60 dBZ: today's three, each split once.

## Today

| Set | n | median B | p90 | max | 16 x 16 fallback |
|---|---|---|---|---|---|
| Live log, all | 772 | 68 | 129 | 161 (before the 157 limit) | 105 (13.6%) |
| Live log, zoom 1 | 637 | 70 | 130 | 157 | 86 |
| All wet tiles, zoom 0 / 1 / 2 | 1200 / 1183 / 1000 | 40 / 37 / 34 | 106 / 94 / 81 | 157 | 3.2 / 3.2 / 2.5% |
| Busy tiles, zoom 0 / 1 / 2 | 600 / 583 / 400 | 102 / 97 / 98 | 140 / 141 / 146 | 157 | 17 / 26 / 37% |

The live rate is higher than the national one because the bot broadcasts while it is raining over Austin. The fallback bites on ragged
rain over a third or more of the tile (median 528 wet cells when it fired): every ragged edge costs a full split. It then throws away three quarters of the
cells to send a packet of about 66 bytes, leaving over half the packet empty. On the wettest Austin tile it draws 34% of the pixels wrong; 32 x 32 would draw 16%.

## What the source can carry

Source pixels per cell side, and share of 64 x 64 cells with no visible pixel at all (filled from neighbours):

| | 32 | 48 | 64 | 128 | 64-cells hidden |
|---|---|---|---|---|---|
| zoom 0, regional | 2.4 | 1.6 | 1.2 | 0.6 | 24% |
| zoom 1, regional | 4.8 | 3.2 | 2.4 | 1.2 | 14% |
| zoom 2, regional | 9.5 | 6.3 | 4.7 | 2.4 | 3% |
| zoom 0 / 1 / 2, national | 0.6 / 1.2 / 2.5 | - | 0.3 / 0.6 / 1.2 | - | 47% at zoom 2 |
| zoom 0, Puerto Rico | 8.8 | 5.8 | 4.4 | 2.2 | 2% |

- 64 x 64 is right for regional pictures at every zoom, and is the limit at zoom 0. National and Alaska pictures: 32 at zoom 0 and 1 (Alaska 48 at 1), 64 at zoom 2.
  The encoder must apply this rule; the prototype refuses any grid above 32 with under one pixel per cell.
- 128 x 128 is real at zoom 2 but needs a median of 562 bytes on busy tiles. Not a candidate.
- The picture's own colour scale is flat yellow from about 39 to 45 dBZ, flat red 50 to 55, flat pink 60 to 65. A 40 or 55 dBZ step would be made up. Hence 20/30/35/45/50/60.
- One pixel is real detail, not upsampling: 16 to 37% of neighbouring wet pixels differ by a level.

## Coders (zoom 1, all wet tiles, whole packets, exact picture)

Mean 16-byte blocks if sent (capped at one packet), and share fitting one packet:

| Tier | Coder | 32 x 3 median/p90 | blocks | fits | 32 x 6 fits | 64 x 3 fits | 64 x 6 median/p90 | blocks | fits |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Quadtree (today) | 37 / 105 | 3.83 | 96.8% | 91.5% | 74.5% | 80 / 407 | 6.27 | 65.8% |
| 1 | + level palette | 33 / 102 | 3.64 | 96.9% | 92.6% | 76.2% | 56 / 384 | 5.56 | 71.3% |
| 1 | Run lengths (Elias gamma) | 38 / 109 | 3.94 | 96.9% | 93.6% | 72.6% | 71 / 351 | 5.98 | 68.7% |
| 1 | **One quadtree per level** | 31 / 82 | 3.30 | 99.4% | 96.5% | 82.8% | 49 / 252 | 5.17 | 78.9% |
| 2 | Static Huffman quadtree | 28 / 73 | 3.08 | 99.7% | 97.6% | 86.6% | 42 / 219 | 4.86 | 82.8% |
| 2 | **Fixed template table + arithmetic coder** | 25 / 61 | 2.80 | 100% | 99.1% | 92.0% | 36 / 170 | 4.43 | 88.7% |
| 2 | Shipped decision tree + arithmetic coder | 24 / 60 | 2.79 | 100% | 99.3% | 92.3% | 36 / 166 | 4.40 | 88.9% |
| 3 | Adaptive template, no table (JBIG) | 29 / 74 | 3.14 | 99.9% | 98.3% | 88.2% | 44 / 202 | 4.87 | 84.3% |
| 3 | Shipped tree, adapting | 24 / 59 | 2.78 | 100% | 99.3% | 92.3% | 35 / 163 | 4.37 | 89.2% |

The full table (all grids, 5 and 7 levels, busy tiles, two-packet share, September) is `prototypes/radar-still/report.txt`. Fits-two-packets for
64 x 6 with the table coder: 96.7%; on busy tiles 1 packet about 34%, 2 packets about 81%.

Boosted trees (300 rounds) on the same contexts would save 2.7% over the template table: *estimate*, entropy only. There is no headroom worth chasing.

## Making it fit

Greedy simplification (cheapest level per cell until it fits) was built and rejected: at 64 x 64 on busy tiles it erased rain (recall at 20 dBZ fell from 1.00 to 0.72,
or 0.85 when tuned against it). The **ladder** is better and simpler: code the tile at 64x6, 64x3, 48x6, 48x3, 32x6, 32x3, keep the ones that fit, send the one closest to the source.

| Zoom 1 | median B | p90 | ms | 1 packet | wrong | dBZ err | prec/recall @20 | @35 | @50 |
|---|---|---|---|---|---|---|---|---|---|
| **All wet (n 1183)** today | 37 | 94 | 289 | 100% | 3.2% | 9.80 | .49/.99 | .29/.98 | .10/.86 |
| One quadtree per level, 32x3 | 30 | 78 | 269 | 100% | 2.9% | 9.23 | .52/.99 | .33/.98 | .12/.85 |
| Table coder, 32x3 | 25 | 61 | 249 | 100% | 2.8% | 9.07 | .52/.99 | .34/.98 | .13/.85 |
| Table coder, 32x6 | 25 | 68 | 256 | 100% | 2.8% | 8.31 | .52/.99 | .34/.98 | .13/.85 |
| **Ladder, one packet** | 33 | 127 | 301 | 100% | 2.0% | 7.06 | .62/.99 | .42/.99 | .21/.89 |
| Ladder, 3 levels only | 33 | 115 | 293 | 100% | 1.9% | 7.62 | .62/.99 | .43/.99 | .20/.90 |
| Ladder, up to 2 packets | 33 | 144 | 337 | 91.4% | 1.8% | 6.66 | .64/.99 | .46/.99 | .23/.93 |
| **Busy (n 583)** today | 97 | 141 | 435 | 100% | 20.4% | 9.04 | .60/1.0 | .32/.99 | .10/.88 |
| Table coder, 32x3 | 73 | 112 | 365 | 100% | 15.0% | 7.39 | .67/.99 | .42/.98 | .17/.86 |
| **Ladder, one packet** | 127 | 151 | 486 | 100% | 12.8% | 6.43 | .71/1.0 | .46/.99 | .20/.88 |
| Ladder, up to 2 packets | 202 | 288 | 748 | 41% | 10.4% | 5.65 | .75/1.0 | .52/.99 | .25/.95 |

- The one-packet ladder picked 64 / 48 / 32 for 52 / 32 / 16% of all wet tiles, 22 / 44 / 34% of busy ones.
- Held to 8 blocks a packet, the ladder costs 288 ms (today 289) and still scores 2.0% wrong, 7.3 dBZ (n 600, `fit.txt`).
- Zoom 0: today 299 ms, 3.1%, 8.13 dBZ; ladder 299 ms, 1.7%, 5.39. Zoom 2: 275 ms, 4.2%, 13.32; ladder 297 ms, 2.2%, 9.83.
- September, zoom 1: today 303 ms, 4.2%, 11.42; ladder 321 ms, 2.5%, 8.25. The tables hold out of season (32x3 table coder 259 ms, -15%).
- Austin's own tiles, held-out days (n 54, few storms): today 379 ms, 9.2%, 13% fallback; table 32x3 323 ms; ladder 438 ms, 5.7%; up to two packets 611 ms, 4.9%.
- Precision at 50 dBZ stays low everywhere: that is the "strongest echo" rule, on purpose. Finer cells double it.

**Two packets.** Worth it only on request: a loss of either packet loses the picture unless the first is a complete coarser one, and the design needs `>part` for radar.

## Recommended packet

Header and tile fields as today, one more byte for the format (grid 2 bits, levels 1 bit, table set 5 bits), `bounds` when partial, then the cells:

- cells inside the bounds, north row first; each cell is "above 0?", "above 1?" ... until no;
- the probability of each answer comes from a table: for the first question indexed by whether 10 neighbours already decoded are wet (1,024 entries), for
  the others by whether 4 neighbours are below, at or above the level asked about (81 entries a level);
- a 32-bit binary arithmetic decoder, integers only. Bytes missing at the end read as zero.
- **No cell bytes means all dry.** Without that rule a dry tile takes 2 to 3 cell bytes and crosses the 13-byte line (one block, 51 ms, on 58 of the 772 live tiles).

Tables: six of 1,186 or 1,429 u16 entries, 21 KB as base64 JSON. One shared table instead of six (3 KB) loses a little: 7.21 against 7.06 dBZ, same airtime.

**Decoder cost, written and run.** JavaScript 31 lines, Swift 29 lines, both 828 of 828 vectors (three grids, both level counts, partial tiles included);
0.11 ms a tile in Node. Today's quadtree decoder is about 55 lines in Swift. The pitfall for third parties is integer width: the product needs 48 bits or
a split multiply (my first Swift version had an operator-precedence bug that only vectors caught). Publish vectors.
Same picture, same bytes: holds, because the coder is integer-only and the ladder's choice is a fixed rule. It holds per table version, so **the tables are wire format**:
a new table needs a new table-set number, and a client without it must say "update the app", never guess.

## Getting there

What the shipped clients do (read in the code):
- Type 12 to 15: iOS gives `.unknown` (`MeshWXDecoder.swift` `decode`), the web client returns the header only (`MeshWXDecoder.js:688`); both reducers note it and move on. Safe.
- Bytes after the quadtree: both ignore them. Safe.
- The flags nibble is full (coarse, partial, source). A `product` value with a spare high bit is **not** safe: old clients would decode the new cells as a quadtree and draw nonsense or throw.
- Any bit changed inside the tree breaks both.

| Route | Who sees what | Zoom 1 cost | Result |
|---|---|---|---|
| A. New type 13, replaces 11 | Old builds get no radar, in broadcasts too | 301 ms (289) | wrong 3.2 to 2.0% |
| B. New type 13 on request only, broadcasts stay 11 | Old builds keep the broadcast | per request | 80% of live tiles are broadcasts, so little changes |
| C. Refinement after the tree of a normal type 11 | Old builds see today's 32 x 32, new ones 64 x 6 | 342 ms | wrong 2.7%, 8.3 dBZ; nothing gained on busy tiles, where the tree fills the packet |
| D. Clean break (v6): new coder is type 11 | Everybody updates | as A | as A, with one decoder to keep |

Use 13, not 12: builds from around 1 to 3 October decoded 12 as the removed detail tile, and spec section 2 currently promises that a bot never sends 12 to 15, so that line must change too.
Since the testers are few and the app can be updated, D, or A with a short overlap, is the sensible route. C is the only one that costs nobody anything, and it gains least where radar matters most.

Cost for A or D: bot about 150 lines (encoder, ladder, tables, builder) plus tests; iOS about 30 lines of decoder, a `size` and level count that are no longer derived from `isCoarse`
(`MeshWXMessage.swift:1311`, `MeshWXRadarLevel`), a 6-colour legend, stored-state migration; web the same; bundle +21 KB; spec 13.1 and 13.2 rewritten, vectors added.

## Things found on the way

- **The map-line mask hides 23% of all pixels and up to half around cities** (47% of the national picture). LOG.md lead 1 asks whether growing it by one pixel is needed.
  It is: without growth 3.1% of 5,496 dry tiles showed false echo and 1.4% a false 50+ cell. Growing only the grey/road class (128) gave no false echo but recovers almost nothing (hidden cells 7.6 to 7.2%).
  A split of that class into red roads (grow) and grey county lines (do not) needs a recalibration and was **not tested**; it is the one no-wire-change route to a visibly better picture.
- National and Alaska tiles at zoom 0 already have cells finer than the pixels (0.6 and 0.75 a cell). Nothing tells the client.
- Spec line 949 says "one [pixel], in a cell of fewer than 12 pixels". The code counts **visible** pixels (`radar/tiles.py`, `strongest`, `seen.size < 12`). Wording only.
- The spec's reason for one packet (type 11 "always one packet") survives this review: the ladder keeps it.

## Limits

- Three and a half December days, one weather regime. September (4 days) is the only other season. No summer afternoon convection.
- Test days follow the training days, so some storms span both. September does not have that problem and agrees.
- Austin held-out is 54 tiles, strongly correlated.
- The 105 coarse live tiles cannot be re-coded: their 32 x 32 was never logged.
- Mesh-wide effect, delivery and loss were not simulated here.

## Reproduce

From `prototypes/radar-still/` (own `.venv`: numpy, pillow, numba, scikit-learn, scipy; cache in `cache/`):

| Command | Gives |
|---|---|
| `.venv/bin/python extract.py` | decode corpus, sample tiles (3 min) |
| `.venv/bin/python train.py` | tables, `models.pkl` (1.5 min) |
| `.venv/bin/python smoke.py 150` | round trips: 552 grids x 11 coders |
| `.venv/bin/python evaluate.py 300; .venv/bin/python report.py > report.txt` | coder table, 5 and 7 levels, trailer (route C), pixels per cell |
| `.venv/bin/python fit.py 150 > fit.txt` | simplification against ladder, 8-block cap |
| `.venv/bin/python headline.py > headline.txt` | decision table, September, Austin, live log |
| `.venv/bin/python vectors.py; node decode.js` | vectors, JS decoder |
| `swiftc -O decode.swift -o DIR/decode; DIR/decode "$PWD"` | Swift decoder |
| `.venv/bin/python bounds.py` | heavy-model ceiling, pixel detail |
| `.venv/bin/python mask3.py` (also `mask.py`, `mask2.py`) | map-line mask test |
| `.venv/bin/python dry.py` | dry-tile bytes, table sizes |
| `.venv/bin/python sheets.py` | the 11 picture sheets |

In `headline.txt`, the "fallback" column is the share that ended on the ladder's last step, so it is 100% by construction for the single-step rows.
