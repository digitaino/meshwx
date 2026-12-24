# Verification of text-requests.md

All scripts re-run from copies in `prototypes/text-requests-verify/` (`./run.sh <script>`; `node matcher.mjs`). `extract.py` reproduced `texts.json` byte for byte; `baseline.py`, `run_static.py`, `strategies.py`, `run_tier3.py`, `disjoint.py`, `journal.py`, `batches.py`, `chat.py`, `wt_defect.py`, `defects.py`, `hwo_zones.py`, `afd_sections.py` gave the reviewer's numbers. New tests below.

## New measurements

- **Whole 12-23 set** (`season.py`; the reviewer sampled 120 AFD, 250 warnings, 200 METAR). Every packet decoded. 4,096 tokens, today -> packed: AFD n=633 4425 -> 1179 ms (-73%), warnings n=799 2409 -> 671 (-72%), METAR n=518 463 -> 295 (-36%). Same as the sample.
- **Split reversed** (fit 12-23, test 12-22, `season.py rev`): AFD -74%, outlook -74%, warnings -75%, rain -52%, TAF -52%, METAR -35%, storm -34%.
- **Another season** (`season.py`): the 12-22 table on Sept/Oct 2026 products in meshwx/tests/fixtures. 19 distinct `>wt` texts: 2.55 bits/char, 1754 -> 665 ms (**-62%**; 1,024 tokens -56%). 98 METARs: -30%. Small, but the gain survives. No AFD from another season is available.
- **Bursts** (`burst.py`): the 56 "burst" packets are 10 clusters, all answers to one user's requests. Single packets sent within 6 s of a request missed their first echo 7/25 = 28%; unasked single packets 33/303 = 11%. The FIRST packet of a burst missed 5/10, later ones 14/46 = 30%. So the excess follows "just after a request", not "just after another of our packets". Cluster bootstrap for bursts: 26-46%.
- **Matcher** (`wtcases.py`, `matcher.mjs`): the web client's own WeatherTextMatch.js on wire-encoded Warnings and Text chunks. 622/1044 = 60% accepted, 87% if the warning is not held, 59% over 559 distinct warnings. With the segment fix (TX-D1): 697/1044 = 67%. D1 is therefore a small part; the rule itself is the problem.
- **AFD key messages** (`misc.py`): in 632 of 633 AFDs the start of the key messages is already in today's 8 packets. The change removes content, it does not add any. 70 of 633 (11%) key-message blocks still overflow 1,192 bytes. Full set: 4425 -> 2410 ms.
- **6-byte framing** (`misc.py`): -2.1% ms, against -1.2% packets.
- **Clean-break request**: shrink sender to 4 bytes and ts to 2 and the head is 10 bytes; opcode + 2-byte argument makes 13 = 1 block, 162 against 214 ms (-24%). Computed, not prototyped. Coordinates (6 bytes) stay at 2 blocks.
- **`rain` reports snow** (`snow.py`): SNOW is in `_RAIN_WORDS` (services.py:700) and only the first word is kept, so `LGT SNOW` prints as "Copper Mtn lgt -6F" under "Rain in CO". At 12-23 18Z at least 263 of 948 "lgt/hvy" items (28%) were snow. In the raw corpus LGT/HVY SNOW is 4,881 of 16,731 such rows.
- **Live demand** (`misc2.py`): data sends 12-19 16:42 to 12-23 21:52, 384 packets, 146.6 s. All 42 app answers went to one user. Text = 3 AFDs, 13.7 s, 9% of first-send airtime; no other Text subject was asked for. TX-1 would have saved about 10 s of 147 s.

## Verdicts

Confirmed: TX-1 (add: scheduler `_GROUP_FIELDS` scheduler.py:560 must learn type 12, or group is not stamped and `>part` fails), TX-2, TX-3, TX-7, TX-10, TX-D1, TX-D2.
Corrected: TX-4, TX-5, TX-6, TX-8, TX-9, TX-D3, TX-D4.
TX-4: the best tested was not listed: priming with all text, 1.67 bits (439 KB), 24% under Huffman 4096. Conclusion unchanged.
TX-5: "`more` is 31 of 1,010" does not show people rarely page. Most replies are one page (wx place and forecast always), so the base must be multi-page replies, which are not logged.
