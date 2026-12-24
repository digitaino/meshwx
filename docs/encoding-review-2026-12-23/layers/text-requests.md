# Text, Not available, Request, `>part` and chat replies

All airtime is one transmission at the bot (tools/airtime.py); multiply by 1 + forwarding repeaters. Corpus: 12-22 (fit) and 12-23 (test, texts already seen on the 22nd dropped). "Measured" = code that ran, with a decoder and a round-trip check. The bot's own loader and pyIEM worked on the corpus as is (136 of 1,078 warning products on the 22nd fell to the bot's own fallback parser).

## 1. What the layer costs today (measured, bot's own builders)

`extract.py`, then `baseline.py`. One row per distinct answer the bot would build.

| Subject | n | text bytes median / p90 / max | carried median | cut | fits 1 packet | packets mean | ms median / p90 |
|---|---|---|---|---|---|---|---|
| Forecast discussion `>afd` | 1251 | 6506 / 11237 / 20219 | 1122 | 100% | 0% | 7.87 | 4473 / 4657 |
| Outlook `>hwo` | 157 | 517 / 1049 / 3057 | 517 | 4% | 1% | 4.34 | 2144 / 4289 |
| Warning text `>wt` | 1392 | 552 / 1071 / 2172 | 552 | 7% | 5% | 4.52 | 2236 / 4289 |
| Rain `>rain` | 349 | 181 / 1035 / 1842 | 180 | 7% | 47% | 2.79 | 837 / 3747 |
| Storm reports `>storm` | 146 | 22 / 409 / 479 | 22 | 0% | 78% | 1.39 | 254 / 1654 |
| TAF | 337 | 184 / 276 / 384 | 184 | 0% | 37% | 1.69 | 837 / 1123 |
| METAR | 1027 | 94 / 127 / 181 | 94 | 0% | 96% | 1.04 | 439 / 541 |
| Space weather | 5 | 67 / 79 / 79 | 67 | 0% | 100% | 1.00 | 347 / 398 |

A discussion reaches the phone at 17% (median) of its length. These two days had active weather, so discussions ran longer than the 4,700 characters measured earlier. ZFP is not served by any request. NPW, WSW etc. are served through `>wt`; SPS has no identity, so no app request reaches it.

Live use, 12-11 to 12-23 (journal): 42 app answers (79 packets), 3 of them `>afd` (8 packets each), no other Text request. Those 3 answers and one national `>wmap` are 32 of the 79 packets and more than half of the airtime (estimate).

## 2. Compression (measured; every packet decodes alone)

`run_static.py`, `run_tier3.py <path for the binary>`, `disjoint.py <binary>`. Body budget 148 bytes: today's 8 header bytes plus 1 byte naming the table. Bits per character on held-out 12-23 text. The last three columns are the mean packets of the whole answer (up to 8).

| Scheme | tier | bundle | AFD | HWO | `>wt` | METAR | TAF | AFD chars/packet | HWO pk | `>wt` pk | TAF pk |
|---|---|---|---|---|---|---|---|---|---|---|---|
| today, UTF-8 | 0 | 0 | 8.00 | 8.00 | 8.00 | 8.00 | 8.00 | 149 | 4.01 | 4.56 | 1.76 |
| 6-bit + shift | 1 | 0 | 6.38 | 6.33 | 6.85 | 8.17 | 8.25 | 186 | 3.26 | 4.14 | 1.79 |
| 6-bit, case lost (no decoder: lossy, size only) | 1 | 0 | 6.02 | 6.01 | 6.01 | 6.03 | 6.02 | 197 | 3.12 | 3.64 | 1.47 |
| byte tokens, 1024 | 1 | 6.5 KB | 3.51 | 3.09 | 3.56 | 4.94 | 4.98 | 337 | 1.91 | 2.48 | 1.30 |
| byte tokens, 4096 | 1 | 37 KB | 2.65 | 2.13 | 2.36 | 3.94 | 3.94 | 448 | 1.45 | 1.78 | 1.08 |
| byte tokens, 16384 | 1 | 98 KB | 2.26 | 1.79 | 1.92 | 3.62 | 3.70 | 524 | 1.31 | 1.51 | 1.05 |
| Huffman, letters only | 2 | 0.3 KB | 4.81 | 4.74 | 5.04 | 6.62 | 6.67 | 247 | 2.62 | 3.23 | 1.61 |
| Huffman + 256 tokens | 2 | 1.7 KB | 3.56 | 3.28 | 3.87 | 4.60 | 4.94 | 334 | 1.95 | 2.66 | 1.30 |
| Huffman + 1024 tokens | 2 | 7.8 KB | 2.77 | 2.42 | 2.79 | 3.76 | 3.86 | 429 | 1.55 | 2.01 | 1.08 |
| **Huffman + 4096 tokens** | 2 | 41 KB (15 KB zipped) | **2.21** | **1.76** | **1.99** | **3.34** | **3.26** | **538** | **1.30** | **1.55** | **1.02** |
| Huffman + 16384 tokens | 2 | 109 KB | 1.97 | 1.56 | 1.67 | 3.09 | 3.10 | 604 | 1.21 | 1.42 | 1.01 |
| deflate + 32 KB preset text | 2 | 31 KB | 3.44 | 2.39 | 2.83 | 4.15 | 3.50 | 345 | 1.62 | 2.03 | 1.02 |
| zstd + 32 KB trained dictionary | 2 | 32 KB | 2.99 | 2.62 | 2.45 | 4.97 | 4.75 | 396 | 1.57 | 1.81 | 1.12 |
| arithmetic, frozen order 2 | 3 | 59 KB est. | 2.76 | 2.54 | 2.72 | 2.86 | 2.70 | 429 | 1.58 | 1.98 | 1.00 |
| arithmetic, frozen order 3 | 3 | 173 KB est. | 2.08 | 1.75 | 1.84 | 2.41 | 2.17 | 570 | 1.26 | 1.49 | 1.00 |
| arithmetic, frozen order 4 | 3 | 389 KB est. | 1.80 | 1.36 | 1.43 | 2.31 | 2.05 | 659 | 1.13 | 1.36 | 1.00 |
| adaptive mixing, primed with 256 KB text | 3 | 68 KB | 2.04 | 1.64 | 1.71 | 2.56 | 2.36 | 582 | 1.23 | 1.42 | 1.00 |
| adaptive mixing, primed with 1 MB text | 3 | 227 KB | 1.77 | 1.37 | 1.41 | 2.30 | 2.07 | 669 | 1.13 | 1.32 | 1.00 |
| adaptive mixing, no priming | 3 | 0 | 7.38 | 7.44 | 7.49 | 7.59 | 7.17 | 160 | 3.73 | 4.42 | 1.64 |

Bundle bytes: token tables = string + NUL + code length; arithmetic = 3 bytes a model node (estimate, not serialised); mixing = the priming text packed by the same coder (32-bit integer arithmetic).

- **A dictionary is the gain.** 6-bit packing alone gives 25%, and none for METAR and TAF. Tokens with whole-byte codes (no bit reader, a five-line decoder) get within 20% of Huffman over the same dictionary at 4096 tokens.
- **Tier 3 buys little more.** Against Huffman + 4096: order 3 saves 6% on discussions at four times the bundle. The best tested (1 MB priming) saves 20% on discussions and moves `>wt` from 1.55 to 1.32 packets.
- **Adapting inside a packet is useless** (500 characters is too few to learn from). Not resetting per packet would save only 5% and would make one lost packet destroy the rest.
- **Unseen offices** (trained on half the offices, tested on the others, next day): Huffman 4096 goes from 2.00 to 2.13 on discussions, 2.16 to 2.25 on warnings. So the gain is not memorised local text.
- **Season is not tested.** The table was fitted on one December day and shows it: it holds the token `8 AM EST Tue Dec 22 2026`. A real table must be fitted on text from a whole year. Summer and hurricane text would do worse on this one; how much is unknown.

### In packets and airtime (`strategies.py`, 12-23)

The same words as today, packed (after today's cut). Mean packets / blocks / ms:

| | n | today | Huffman 1024 | Huffman 4096 | one packet today -> 4096 |
|---|---|---|---|---|---|
| afd | 120 | 7.88 / 75.5 / 4435 | 2.99 / 25.1 / 1520 | 2.32 / 19.7 / 1188 (-73%) | 0% -> 0% |
| hwo | 77 | 4.01 / 35.6 / 2125 | 1.55 / 11.5 / 715 | 1.29 / 8.6 / 549 (-74%) | 1% -> 75% |
| `>wt` | 250 | 4.56 / 41.6 / 2470 | 1.91 / 15.1 / 925 | 1.48 / 11.0 / 685 (-72%) | 7% -> 64% |
| rain | 171 | 3.71 / 33.3 / 1985 | 2.18 / 17.1 / 1053 | 2.04 / 15.4 / 954 (-52%) | 28% -> 46% |
| storm | 47 | 1.72 / 13.9 / 847 | 1.28 / 7.3 / 491 | 1.28 / 6.9 / 471 (-44%) | 55% -> 72% |
| taf | 173 | 1.76 / 13.6 / 839 | 1.08 / 7.0 / 452 | 1.02 / 6.1 / 403 (-52%) | 32% -> 98% |
| metar | 200 | 1.04 / 7.0 / 450 | 1.00 / 3.9 / 300 | 1.00 / 3.7 / 289 (-36%) | 96% -> 100% |

Forecast discussions (n = 120):

| | packets mean (median) | ms | characters, median |
|---|---|---|---|
| today, eight sent blind | 7.88 (8) | 4435 | 1118 |
| key messages only, plain Text, no wire change | 4.58 (4) | 2495 | 548 |
| key messages, Huffman 4096 | 1.88 (1) | 926 | 548 |
| up to 8 packets, Huffman 4096 | 7.68 (8) | 4440 | 4294 (24% whole) |

A separate 1024-token table for METAR and TAF (11 KB) gives 2.67 and 2.64 bits per character, but only 23 and 45 ms less an answer than the shared 4096 table. Not worth a second table.

### How it could go on the air

- **Additive.** Type 12 "Packed text": the 8 bytes of Text, plus a table number. Old decoders ignore the type whole. The bot sends it only to a Request whose flags bit 0 says "I read packed text"; bots ignore Request flags today (spec 11), so an old bot answers in plain Text. A request without the bit, by DM or as channel text, gets type 6 as now. Cost: an old phone listening in does not learn from the answer.
- **Not** a flag on type 6: Swift throws `badUTF8` (MeshWXDecoder.swift:322) but a decoder that ignores unknown flags could print garbage.
- **Clean break.** The same coding inside type 6, framing 6 bytes instead of 9: 1.2% fewer packets (2,932 -> 2,898). The break itself buys almost nothing here.
- **Table number is compulsory.** With the wrong table a packet decodes without an error into `with Wind c. I-turn  ifean .areaTn753Z AUTOwterer...`. A client without the table must say "update the app" and re-ask without the flag bit. Token tables and frozen integer counts have no rounding traps; the mixing model has many (table sizes, shifts, order of priming), and every port must match it exactly.
- `_afd_body` stops at 4,000 characters (broadcaster.py:674); a packed discussion reaches that limit, so it has to go.

## 3. Multi-packet mechanics

- **Overhead**: 8 bytes of 157 per chunk (5%); subject, group, idx and total are 4 of them. Packing them saves 1.2% of packets (above).
- **Packets sent in a burst are lost at the first hop about three times as often** (`batches.py`, journal 12-19 to 12-23, 384 data packets). Not echoed the first time: 40 of 328 sent alone (12%, 95% interval 9-16%), 19 of 56 with another data packet within 5 s (34%, 23-47%). For 110-157 byte packets: 14% (n=110) and 34% (n=38). The bot starts packets 2.0 s apart (scheduler.py:49, `TX_SPACING`); a full packet is 0.58 s and its flood is still being repeated when the next one starts. That is the likely cause, not proven. An 8-packet answer is therefore about 10.7 transmissions, not 8 (estimate from the 34%).
- After the one resend, 15 of 383 (4%) had no echo. At 4% loss a packet, 8 packets all arrive 72% of the time, 2 packets 92% (estimate; a phone's own loss is not logged).
- One field case of a phone: `>wmap`, 8 packets, then `>part 222 0,5,6`: 3 of 8 missing. It is the only `>part` in the journal. Repair cost 3 packets (465 B) and a request instead of 8.
- **Paging beats sending 8 blind.** Two packets at a time, each further page costing a 214 ms request: 1,164 ms for page 1, 1,378 ms for each later page, 5,298 ms for all four against 4,656 ms blind. Paging is cheaper unless the reader goes to the last page. People rarely do: `more` is 31 of the 1,010 lifetime requests.
- **`>part` needs no change.** It is 29 bytes for three indexes, two blocks.

## 4. Requests

44 Request datagrams in the journal: 16-43 bytes, median 22.5; 33 are 2 blocks (214 ms) and 11 are 3 blocks (254 ms), all of them `>radar lat,lon` or `>f lat,lon`. The 40-byte text limit was never reached (longest 29).

A binary request (opcode + packed argument, `journal.py`) would be 15-28 bytes, always 2 blocks. It saves 40 ms on requests with coordinates and 0 on the rest: 10 ms a request on the real mix (4%). It costs a second grammar next to the typed one. **Not worth it.** The fixed 14 bytes leave 15 characters of text in two blocks.

## 5. Not available

- 6 bytes, one block, 162 ms. **7 more bytes are free**: anything up to 13 costs the same. Both decoders read 6 bytes and ignore the rest (MeshWXDecoder.swift:339, MeshWXDecoder.js:446), and spec 2.5 requires that.
- Of 8 `>w` answers in the journal, 6 were reason 0, which on that request nearly always means "nothing active there". That is the good news, and the app shows "has no data for that yet" (L10n `weather.request.notAvailable.noData`).
- **Proposal**: append `detail` u8 (0 not said, 1 looked and nothing is active, 2 nothing held, 3 starting up, 4 held but too old, 5 report not issued for this place), `retry` u8 in minutes, and 2 bytes of the asker's key plus 1 byte of `ts`, which name the request exactly and end the letter ambiguities (`w`, `s`, `x`). 11 bytes, still 1 block, reasons unchanged, so old builds see what they see now.
- **Silences**: a request inside 2 s, `>part` inside 30 s, `>radar` over budget. Answering them costs 162 ms each; the first two are cases where another packet is already coming, so silence is defensible. `>radar` over budget should answer with `retry`: today the app waits 20 s and sends a second time.

## 6. Chat replies (`chat.py`: 40 places x 8 moments through the bot's own renderer)

| Command | n | chars median / p90 / max | over 1 page | pages mean | page 1 ms | all ms |
|---|---|---|---|---|---|---|
| wx place | 320 | 60 / 93 / 119 | 0% | 1.00 | 376 | 376 |
| forecast | 320 | 99 / 116 / 133 | 0% | 1.00 | 456 | 456 |
| warn place | 320 | 37 / 58 / 157 | 3% | 1.03 | 300 | 311 |
| metar | 320 | 113 / 137 / 171 | 6% | 1.06 | 503 | 518 |
| taf | 320 | 168 / 277 / 456 | 56% | 1.70 | 535 | 833 |
| outlook | 320 | 49 / 436 / 3082 | 16% | 1.88 | 356 | 831 |
| storm ST | 40 | 22 / 185 / 462 | 15% | 1.27 | 329 | 458 |
| rain ST | 40 | 296 / 1216 / 1598 | 62% | 4.08 | 498 | 2138 |
| warn ST | 40 | 452 / 849 / 1109 | 80% | 4.15 | 518 | 2172 |
| wx ST | 40 | 121 / 138 / 146 | 0% | 1.00 | 515 | 515 |
| wx (country) | 8 | 228 / 236 / 237 | 100% | 2.00 | 582 | 1030 |
| warn (country) | 8 | 350 / 365 / 369 | 100% | 2.88 | 582 | 1510 |
| help | 1 | 140 | 0% | 1 | 582 | 582 |

Only page 1 is sent until someone types `more`, so long lists cost little unasked. All 17 real replies in traffic_recent.json were one page (51-132 characters). Lifetime use is wx 201, forecast 141, sat 60, warn 56, metar 38.

Wording that spends airtime for little:
- **METAR remarks.** Leaving out `RMK ...` takes the mean from 518 to 370 ms and two-page replies from 6% to 0. The cost: remarks hold peak wind, precipitation and sea-level pressure, and METAR readers may want them.
- **Forecast point name.** `(San Marcos Airport 27km)` -> `(27km)`: 456 to 419 ms.
- Together about 11 s of airtime over the 1,010 lifetime requests. Real, but small.

## 7. Defects

1. **`>wt` sends another area's text.** warnings.py:586 passes the whole product to `_extract_warning_description`, which stops at the first segment's end. Of 1,044 active warnings checked (3 moments), 205 (20%) got a different segment's WHAT/WHERE/WHEN; that is 29% of the 712 in multi-segment products. Example EC.W.ABQ.3: sent "9 below ... South Central Mountains", its own segment says "13 below ... Glorieta Mesa". Fix: pass the segment (`seg.unixtext`), as the headline code just above already does. No wire change. (`wt_defect.py`)
2. **`>hwo` sends the first segment to everyone.** services.py:344 and 372: `hwo_summary` stops at the first `$$` and ignores the zone. 83 of 168 products have segments that differ; in the newest outlook of 39 offices, 355 of 1,384 zones (26%) get words that are not theirs, 289 of them less than 80% alike. The chat `outlook` command shares it. (`defects.py`, `hwo_zones.py`)
3. **The apps would not recognise many `>wt` answers.** The match needs the event's name in packet 0 and, when the warning is held, one of its area names in the text (WeatherTextMatch.swift:49-60, WeatherTextMatch.js:69-74). Replaying that rule in Python over 1,044 answers: 622 accepted (60%), 282 name none of the areas, 140 lack the event name in packet 0. Defect 1 causes part of it; NWS text such as "Portions of southern Delaware" causes the rest. The request then shows as unanswered and is sent a second time. Not run in the apps themselves. Fix: the bot starts the text with the identity (`EC.W.ABQ.3 `, about 11 bytes) and clients match that.
4. **The headline can be another hazard's** when a segment carries several: `headlines[vtec_index]` (warnings.py:569) assumes the lists line up. A Coastal Flood Advisory went out headed "HIGH SURF ADVISORY". Seen, not counted.
5. **`rain` drops the word rain.** services.py:775 keeps the first word of `LGT RAIN`: 4,689 of 6,029 items (78%) read "Marathon lgt 77F".
6. **`rain` can invent a temperature.** services.py:772 starts from 60F and takes the next number in the row; 93 of 21,351 rows have an N/A temperature, so the figure shown is another column's or 60.
7. **`Non-Tstm Wnd Dmg` prints as "Non-Wind Dmg"**: render_text.py:311 replaces the shorter `Tstm Wnd Dmg` first. 2 of 146 answers.

## 8. What I would do, in order

1. Fix defects 1 to 3 in the bot (no wire change).
2. `>afd EWX` sends the key messages, `>afd EWX 2`, `3` the rest in pages (no wire change; 93% of discussions have a KEY MESSAGES section; an old bot answers reason 0). -44% for a first answer.
3. The free bytes in Not available.
4. Type 12 with a token table fitted on a year of text. Huffman + 4096 if the 41 KB is acceptable; 1024 tokens (7.8 KB) already gets about 90% of the airtime saving.
5. Not: tier 3, binary requests, a clean break for this layer's sake.

## 9. Reproduce

`cd prototypes/text-requests`, with the shared venv's python and PYTHONDONTWRITEBYTECODE=1: `extract.py` (first; writes data/texts.json), `baseline.py`, `run_static.py` (about 10 min), `run_tier3.py /path/for/binary`, `disjoint.py /path/for/binary`, `strategies.py`, `afd_sections.py`, `journal.py`, `batches.py`, `chat.py`, `wt_defect.py`, `defects.py`, `hwo_zones.py`.

## 10. Limits

- Two December days; the table's year-round gain is unknown. The zstd 112 KB dictionary run timed out and was dropped.
- No prototype in Swift or JS; costs there are judgement.
- METAR, TAF, storm, rain and `>wt` were sampled at four moments a day; METAR and TAF from 150 random stations each time.
- Test sizes in section 2: 120 discussions, 77 outlooks, 250 warnings, 47 storm, 171 rain, 200 METAR, 173 TAF.
