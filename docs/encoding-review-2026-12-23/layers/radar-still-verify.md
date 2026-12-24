# Verification of "Radar tile: resolution, levels and the cell coder"

The reviewer's numbers reproduce exactly: corpus, tables, `report.txt`, `headline.txt` and the vectors were rebuilt from the GIFs and match (JS and Swift 828/828). The coder is sound. What does not hold is the framing of the two main gains for WX-AUS's own traffic, and two larger things were missed: a live bug that hides most heavy rain, and a fix for the fallback that needs no format change.

## Fix first: the bot reads the 50-55 dBZ red as under 50

`meshcore_weather/radar/picture.py` `_palette_levels` gives a colour the dBZ of the **first** scale pixel that has it (`argmin`). The flat red block starts at the "50" label, but the pixel formula puts that first pixel at 49.41 or 49.83. The test is `>= 50`, so the whole block becomes level 2. Real level 3 starts at the dark red, about 56 dBZ.

- 682 pictures, 14 products: 10,656 of 10,657 visible pixels of that red are read as moderate (`red.py`).
- 4,000 wet zoom 1 tiles: heavy cells sent are 28% of what they should be; 39% of the tiles that should show heavy show none (`red2.py`).
- Live: 51 fine packets have their GIF in the corpus. The repo code cuts all 51 exactly as sent; they carried 163 heavy cells and should have carried 417 (`livecheck.py`).
- The pink from 60 has the same fault (59.9), so the proposed 60 step would also be read too low.
- Every "@50" figure in the review is really "@56". Its sheets show the red as orange or yellow.
- With the scale read correctly (49 and 59 as cut-offs) the coder results barely move: zoom 1 today 289, table coder 250, ladder 302 ms; busy 434 / 372 / 487 (`fixed/headline.txt`). The recommendations survive.
- No wire change. Anything that keys on level 3 (a broadcast with `min_level` 3) changes behaviour when it is fixed.

## Do next, no wire change: prune the tree instead of dropping to 16 x 16

A tile that does not fit can stay an ordinary 32 x 32 type 11 tile: merge the cheapest 2x2 blocks to their maximum until the tree is 145 B. Old builds decode it as they decode any fine tile (checked with `v5._radar_unpack`; the bytes are the canonical ones). Held-out December and September tiles that fall back today:

| Zoom 1, n 312 | ms | wrong | dBZ err | precision / recall @35 |
|---|---|---|---|---|
| 16 x 16 today | 339 | 40.3% | 10.91 | .30 / .99 |
| pruned to 109 B | 439 | 33.2% | 10.34 | .31 / .99 |
| pruned to 157 B | 582 | 25.2% | 8.43 | .39 / .99 |
| 32 x 32 exact (does not fit) | - | 22.6% | 7.58 | .45 / .99 |

Better than 16 x 16 on every one of 1,138 tiles (zoom 0, 1, 2). It costs up to 243 ms more on the 14% of live tiles that fall back. Pictures: `sheets/radar-still-verify/pruned_fallback.png`. This takes away much of RS-1's fidelity gain on busy tiles; RS-1 then stands mainly on airtime.

## Verdicts

| Id | Verdict | In one line |
|---|---|---|
| RS-1 | corrected | -21% is for fine tiles only. Over all live traffic about -13 to -16% |
| RS-2 | corrected | On the wetness WX-AUS really sends, +8 to +10% airtime, not "about today's" |
| RS-3 | confirmed | |
| RS-4 | confirmed | -7% on the live wetness mix |
| RS-5 | corrected | On busy tiles it is worse than today, not level |
| RS-6 | confirmed | |
| RS-7 | corrected | Same conclusion; heavy model saves 4.3%, not 2.7% |
| RS-8 | confirmed | |
| RS-9 | confirmed | |
| RS-10 | confirmed | |

### RS-1

- 661 fine live tiles: 359 to 284 ms, or 280 (-22%) with "no cell bytes means dry", which the 284 does not use.
- Holds in every month from September to December, on scheduled tiles (-22%) and requests (-20%), with tables fitted on September, on 12-23/24, or without the Southern Plains product. No tile gets dearer. This live log spans three months, so the season caveat is weaker for RS-1 than the reviewer says.
- Left out: the 105 coarse tiles. They cost 339 ms today and become 32 x 32 at about 481 ms (mean of held-out zoom 1 tiles that fall back). Estimate for all 766: 356 to about 308 ms, **-13%**. Reweighting held-out zoom 1 tiles to live wetness gives 341 to 285 (-16%), September 357 to 302 (-15%).
- Unstated cost: today's decoder refuses a packet cut short (100 of 100 half packets). The new one reads zeros and draws something. A wrong table does the same. It needs a table number, and a check that the data is consumed.

### RS-2

- "301 against 289 ms" weights by all wet tiles in the country, 60% of them nearly dry. Weighted to live zoom 1 tiles: 341 to 369 ms (December), 357 to 394 (September); wrong 7.1 to 4.4%, 8.2 to 5.0%. The reviewer's own Austin set says +16%.
- The grid changes between 38% of consecutive pictures of the Austin tile (25 of 65), 55% when it is wet (n 11). The picture will visibly jump between sizes, in stills as well as loops.
- On the wettest Austin tiles the ladder gives 32 x 32, so there it answers "too coarse" no better than pruning does (sheet, rows 1 and 2).
- National tiles at zoom 1 gain nothing (7.5% before and after).
- CPU is not an issue: six encodes in plain Python take 27 ms a tile on this Mac.

### RS-5

Same 948 tiles: 291 to 347 ms, wrong 3.3 to 2.8%. Busy (479): 441 to 475 ms, wrong **20.5 to 23.1%**, dBZ error 9.15 to 8.58. The ladder on the same tiles: 318 ms and 2.0%; busy 527 ms and 12.8%.

## Reproduce

From `prototypes/radar-still-verify/`, `PY=../radar-still/.venv/bin/python`: `$PY extract.py; $PY train.py; $PY evaluate.py 300; $PY report.py; $PY headline.py; $PY vectors.py` (the reviewer's scripts, copied), then `$PY verify.py`, `verify2.py`, `red.py`, `livecheck.py`, `sheet.py`, `mask3.py`, `bounds.py`. In `fixed/`: `extract.py`, `train.py`, `headline.py`, then `red2.py` one level up. `results.pkl` and `headline.pkl` were deleted for size; `evaluate.py` and `headline.py` rebuild them (copy `results.pkl` into `fixed/cache/` first).

## Limits

The all-traffic RS-1 figure is an estimate, because the live coarse tiles' 32 x 32 grids are lost. No summer convection in the picture tests. The pruning rule is a first try; a better damage measure may do more.
