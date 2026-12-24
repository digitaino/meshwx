# Verification: Observations (type 4) and Forecast (type 5)

I copied the reviewer's scripts, re-ran them with an empty cache, and every printed number reproduced. The corrections below come from tests the reviewer did not run. Airtime is one transmission, from `tools/airtime.py`.

## Corrections that matter

1. **OF-5, layout B.** 582 to 334 ms reproduces, but only for full batches on the held-out half. Austin over all 46 h: 339 ms (42 % less). All 2,760 batches, short ones included: 530 to 314 ms (41 % less).
   - Its real risk was understated. If the phone's bundle has one station more or fewer inside the batch's reach than the bot's, the **whole** batch is rejected (248 of 248 trials). Today `stations` is append-only and a newer bundle does no harm (spec 16.3).
   - Cure 1: put the table length in the packet (about 1 byte, not built). Cure 2: explicit 12-bit station ids. Measured: Austin median 80 B, 376 ms (35 % less); all batches 350 ms (34 % less). No dependence on bundle order.
   - It cannot carry calm wind with a gust, which today's wire can (1 of 43,938 readings; the round trip fails there).
2. **OF-4 and OF-8, day/night split.** The prototype cuts days at 06 and 18 h local. In Eastern time the 12-hourly columns fall at 07 and 19 h, so day and night rain chance are swapped for 171,423 of 171,572 values, and the night value is wrong on 5,683 of 8,461 Eastern days. Cut at 12Z and 00Z instead. Sizes are unchanged (61 B and median 37 B).
3. **OF-13 is twice as common.** The reviewer's test (local hour <= 6) misses Eastern time. By UTC column, 64,075 of 254,867 days (25 %, Eastern 37 %) show the previous night's higher chance, not 11 %.
4. **OF-3, mist.** 5,083 of the 6,015 mist reports already send a cloud code, which code 12 would replace. Only the 932 "clear" ones are a free gain. Code 12 is also numerically above rain (8) to drizzle (11), so the parser's `<` test would let mist override rain.
5. **OF-14.** The proposed visibility steps still round 3,451 of the 8,138 fractional readings (1 1/4, 1 3/4, 2 1/2, 3 1/2), and clamp readings above 10 miles. It does not need a clean break either; see below.
6. **OF-8, reversed split.** Mean 218 ms, 89 % in 2 blocks (reviewer: 215 ms, 95 %).
7. **OF-1.** 86 % reproduces. By kind: snow only 12,616 of 15,758 lost; ice 265 of 303; days with rain as well 8,130 of 8,470, where the code puts rain first on purpose. For "likely" or "definite": 5,901 of 8,359 (71 %). None in the Austin office's forecasts on these days.
8. **OF-2.** 100 % reproduces, but 60 % of class-only days are "LT" (light), where 0 is close.

## Missed options

| Option | Compatibility | Measured |
|---|---|---|
| Send 6 forecast days instead of 7 | no wire change | 42 B, 3 blocks, 254 ms: OF-7's whole saving today, for the seventh day |
| Half-day entries, already in spec 7 and merged into day rows by both clients | no wire change | 14 entries: 82 B, 6 blocks, mean 398 ms against 306. Old builds show night data with no client work |
| Variable-wind bit and quarter-mile bits after the ages | additive | full batch 152 B, still 10 blocks; 173 of 2,760 (all short batches) cost one block more |

Other gaps: a new type should not be 12. That number was a radar detail tile in the iOS source for an hour on 2026-10-03 (26d3bd043, removed in ce8996c64); I found no sign that a build with it was shipped. The spec says the home forecast goes out every 6 hours; the live schedule is every 3.

## Compatibility, run rather than read

The shipped Swift decoder, compiled from a copy, read 299 of 299 packets with extra tail bytes exactly as today's, and an unknown type 12 as unknown. JS: 259 of 259, and type 12 as unknown. Python: the assertions pass.

## Also confirmed

- The 44-byte forecast had no decoder. I wrote one: 36,444 of 36,444 round-trip, 254 ms.
- The fixed 3-hourly layout had no decoder. Written: median 65 B, 337 ms.
- Huffman observations, split reversed: 295 ms against 299. Arithmetic 278 against 287.
- 3-hourly Huffman, reversed: 255 ms, 4 of 3,995 need 4 blocks.
- Forecast wind is passed to the icon function in iOS, but that function reads only the `windy` flag; no view shows the speed.
- Austin batches: 235 of 552 temperatures are 1 F or more off the T group.

## Limits

Two December days, all in one season. The 6-day and half-day sizes are computed from today's packets (12 + 5 bytes an entry). The rejection test removes one random silent station; how often the tables will change is unknown.

## Reproduce

From `encoding-review/prototypes/obs-forecast-verify/` (outputs are in `logs/`):

    for s in baseline_obs baseline_fc defects obs_codecs fc_codecs entropy additive; do ./run.sh orig/$s.py; done
    ./run.sh v_obs.py     # Austin, short batches, reversed split, explicit ids, bundle mismatch
    ./run.sh v_fc.py      # reversed split, 44-byte decoder, PoP columns, snow by kind
    ./run.sh v_misc.py    # mist, night tail by zone, fixed 3-hourly decoder
    ./run.sh v_fix.py     # corrected half-days, variable-wind and quarter-mile tail
    ./run.sh swift_pairs.py > swift/pairs.txt; cd swift; swiftc -o /tmp/swdec *.swift; /tmp/swdec pairs.txt
