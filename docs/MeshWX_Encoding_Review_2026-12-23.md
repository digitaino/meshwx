# MeshWX encoding review, 2026-12-23

A review of how MeshWX v5 encodes weather, layer by layer and as a whole, to decide whether the
wire format should change. Nine layers were each reviewed with prototypes run on real data, and
each review was then re-run by an independent verifier whose job was to refute it. 111 findings:
65 confirmed, 45 corrected (the corrected figures are the ones used here), 1 could not be verified,
none refuted.

> **Status, 2026-12-24:** the faults in 3.1 and 3.2 are fixed and live on WX-AUS (5cd1f7f to a0f1082),
> except the Connecticut counties (AL-D1) and the packet spacing trial (D-1). TX-D3 is solved only
> for Packed text, which carries a tag naming its request; a plain `>wt` Text is still matched by its
> words. From 3.3, live: AL-3, CAD-3, CAD-4 and the pruned 32×32 radar tile in place of the 16×16
> fallback. Not done: coverage once a day (CAD-1), the forecast on issuance (CAD-2), the 6-day
> forecast, and `>afd` with the key messages (TX-5). From section 4, Packed text (TX-1) is live as
> type 13, asked for with one Request flag bit, with its table fitted on products sampled across
> 2026; the rest is not built. The clean-break formats in 5.2 to 5.4 are not built. The current
> contract is [`MeshWX_v5_Spec.md`](MeshWX_v5_Spec.md).

Nothing was changed in the bot, the apps or on the Pi. The layer write-ups, with the commands that
reproduce every number, are in [`encoding-review-2026-12-23/layers/`](encoding-review-2026-12-23/layers/);
the radar pictures are in [`encoding-review-2026-12-23/sheets/`](encoding-review-2026-12-23/sheets/).
Finding ids below (RS-1, OF-5, ...) point into those files.

## 1. The answer

**Do not make a v6 for tidiness or for the header.** The same content in a uniform, cleaner format
saves 1.9 % of airtime (SY-7). Shrinking the 4-byte header by 1, 2 or 3 bytes saves 0.1 %, 1.6 % or
2.5 % (D-5).

**Three format changes are worth having, and they are separate decisions:**

| Change | Gain | Old TestFlight builds |
|---|---|---|
| Packed text (TX-1) | 72-74 % less airtime for discussions, outlooks and warning texts; or 3.8 times the text in the same packets | Keep working: sent only to an app that asks for it |
| Compact observations (OF-5) | 35 % less airtime on the hourly batch, the largest thing the bot sends; or 31 stations where 12 fit | Lose hourly observations: clean break |
| Radar with a fixed-table coder (RS-1, RS-2) | 13-16 % less radar airtime, or a sharper picture for 8-10 % more; the 16×16 fallback goes | Lose radar: clean break for broadcasts |

**Fix first, with no format change.** The review found faults that cost more than any encoding
gains: the bot sends 28 % of the heavy radar cells it should, drops snow and ice from 86 % of the
forecast days that have it, and sends another area's text for 20 % of warning-text answers.
Section 3 lists them.

**Complexity.** Adaptive arithmetic coding is not worth it anywhere. Plain bit-packing gets most of
the gain for alerts and observations. Text and radar need one step more: a fixed table shipped in
the client bundle. The decoders are small (14 to 31 lines); the cost is that the table becomes part
of the wire format.

**How much is at stake.** WX-AUS transmits 43 seconds a day, 0.05 % of the time (CAD ledger, 101
hours). All the clean-break changes together would take about 7 to 8 seconds a day off that
(section 6). The stronger reasons to change are content, a sharper radar picture, more stations,
whole discussions, and fewer lost answers.

## 2. What the bot puts on the air today

Measured from the Pi's journal, 2026-12-19 16:42 to 12-23 21:52 (101 hours), resends included,
at the bot's own radio.

| Consumer | s/day | Share | Typical packet |
|---|---|---|---|
| Observations, hourly | 15.9 | 37 % | 147 B, 10 blocks, 582 ms |
| Radar pushes, every 30 min while wet | 6.8 | 16 % | median 69 B, 364 ms |
| `>afd` answers (three in the window) | 4.1 | 9.5 % | 8 packets, about 4.4 s |
| Forecast, every 3 h | 2.6 | 6 % | 47 B, 4 blocks, 306 ms |
| Chat replies to typed commands | 2.5 | 6 % | plain text |
| Coverage, every 3 h | 2.2 | 5 % | 39 B, 3 blocks, 254 ms |
| Digest, every 3 h | 1.9 | 4 % | 10-34 B |
| `>wmap`, `>radar`, `>w`, warnings and cancels, other | 7.0 | 16 % | |
| **Total** | **43.0** | | 70 % unasked, 30 % asked |

Three facts shape everything else:

- **Airtime moves in 16-byte steps.** The data is encrypted in 16-byte blocks, so lengths 1-13 cost
  the same, 14-29 the same, and so on up to 157. A saving that crosses no step saves nothing. The
  first block of a packet costs 162 ms and each further block 51 ms, so 42 % of all airtime is
  first blocks. The shared model matched the bot's measured echo times within 3 %.
- **Resends are 14.5 % of airtime.** Every echo the bot heard came through one repeater.
- **Across the mesh** each transmission is repeated by a median of 5 named repeaters (range 1 to 34),
  so the mesh total is several times these figures. The log keeps too few paths for a better number.

The sample is thin: 4.2 days of journal, one app user, December, no severe weather near Austin.

## 3. Fix first: no wire change

### 3.1 Wrong or missing weather

| Id | Fault | Measured | Fix |
|---|---|---|---|
| RS, verifier | Radar: the 50-55 dBZ red is read as under 50, so "heavy" really starts near 56 dBZ (`radar/picture.py:177`) | 28 % of due heavy cells are sent; in 51 live packets 163 went out where 417 were due | Bot. Every radar sheet in this review carries the fault |
| OF-1 | Forecast ignores the PFM rows for snow, sleet and freezing rain (`parser/pfm.py:60-79`) | 21,011 of 24,531 forecast days with a daytime chance of snow or ice go out with no sign of it | Bot parser |
| OF-2 | Forecast wind is 0 mph for days 4-7 | 100 % of those entries; about 40 % materially wrong | Bot parser |
| OF-13 | Daily rain chance takes in the previous night | 25 % of days (37 % in Eastern time) | Bot; split on UTC columns |
| OF-3 | METAR: mist sent as clear, freezing and patchy fog lost, temperature from whole Celsius | 932 mist-as-clear and 815 fog reports of 155,191; 43 % of Austin temperatures 1 °F off | Bot parser |
| TX-D1 | `>wt` takes the first segment of a product (`warnings.py:586`) | 205 of 1,044 active warnings get another area's text | Bot |
| TX-D2 | `>hwo` and chat `outlook` send the first segment to every zone | 355 of 1,384 zones (26 %) | Bot |
| TX-D3 | The apps' rule for accepting a `>wt` answer | Rejects 40 % of right answers; still 33 % after TX-D1 | Bot starts the text with the identity; iOS and web match on it |
| TX-D4 | Rain reply keeps "lgt" and drops the word after it | Light snow is listed as "lgt" under "Rain in ..." (28 % of such items at one moment) | Bot |
| AL-D2 | A polygon that shrinks with the same vertex count is never re-sent (`v5_builders.py:396`) | 66 changes in 51 events in 48 h, 62 of them over 10 % of the area | Bot, one line |
| AL-D1 | Connecticut counties (CTC001 style) missing from the bundle and the bot's county table | 13 sends named an area with no outline; a county-only watch would not be broadcast by a Connecticut bot | Bundle and bot table |

### 3.2 Lost answers

| Id | Fault | Measured | Fix |
|---|---|---|---|
| D-4, CAD | Answers to requests heard directly leave at once, while the repeater is still repeating the request (`main.py:94`) | Single-packet answers echoed first time 8 of 15 when sent within 0.7 s, 17 of 19 otherwise (p = 0.03) | Bot: the 1-1.5 s wait already used for relayed requests |
| D-2 | The app resends a request at 10 s; the bot ignores copies for 12 s | 2 of 3 resends in the log got nothing | Bot constant to about 7 s, and cancel the pending echo resend |
| D-3, RL-8 | A lost radar tile, loop picture or sweep cannot be asked for again for 5 minutes; the window is shared with the scheduled push | One case in the log; about one loop ask in six on the bot's own tile loses its newest picture | Bot: a copy of a request skips the window once; loop asks get the pictures they do not list |
| D-1 | Packets inside multi-packet answers reach fewer observers | 6.7 observers on average against 12.8 for large packets sent alone | Unproven cause. Trial: vary the delay before the first packet and the spacing, compare `observed_repeats` |
| CAD-11 | No advert logged since the restart of 12 December | `MCW_ADVERT_INTERVAL_HOURS=12` on the Pi; 268 hours without one | Needs a look on the Pi |

### 3.3 Airtime and freshness

| Id | Change | Gain | Price |
|---|---|---|---|
| CAD-1, AL-6 | Coverage once a day and on a configuration change | -1.9 s/day (-4.4 %) | A phone that misses it waits a day unless it asks; both apps ask `>cov` once when they hold none |
| CAD-2 | Forecast when a new one is issued, at most 12 h apart | -1.5 s/day (-3.4 %) | Today's repeats cover for lost packets |
| OF, SY verifiers | Forecast of 6 days, not 7 | 47 to 42 B, 4 to 3 blocks, 306 to 254 ms | The seventh day |
| AL-3 | Stop re-sending a warning because its start has passed | 124 of 816 updates, 4.5 % of warning airtime | None. Drop the past start on both sides of the comparison, or updates rise to 996 |
| TX-5 | `>afd` answers with the key messages; the rest by page | 4,425 to 2,410 ms (-46 %) | Sends less; old builds have no button for the rest |
| CAD-3 | Pin the observations job to a clock minute | Mean reading age 10-13 min instead of 28 | None in airtime |
| CAD-4 | Radar push follows the picture's own time | Removes most of a median 9-minute wait | None in airtime |
| RS, verifier | A tile that does not fit: prune the 32×32 tree to fit instead of dropping to 16×16 | Wrong pixels 40 % to 25 % on those tiles (14 % of live tiles) | Up to 243 ms more on those tiles. Old builds read it as an ordinary tile |

Do not slow the observations or the digest (CAD-6): 52 % of station readings change noticeably
each hour, and one phone asking `>o` costs more than the batch it replaces.

### 3.4 Housekeeping

- About 3,000 lines of v4 code in the bot are unreachable: most of `protocol/meshwx.py` and
  `protocol/encoders.py`, all of `protocol/fec.py` (D-11).
- `protocol.json` still ships v4 tables with the same names and other numbers (SY-10).
- The spec says a 172-byte companion frame; it has been 176 since firmware 1.16 (D-12). The
  157-byte limit does not move.
- Spec section 12 says about five packets for a national `>wmap`; on 23 December it needed 15 to 19
  and was cut at 8 with 55 % of the areas dropped (AL-D4).
- Thirteen of 33 plausible implementer mistakes pass every test vector; about seven more vectors
  close the gap (SY-6).
- A zero-vertex polygon and a stray event-0 sweep entry are read three different ways by the bot,
  iOS and web (AL-D3, C-D1). No bot sends either.
- The live schedule sends the forecast every 3 hours; the spec says 6.

## 4. Additive changes: old builds keep working

The boundary was measured on seven compiled iOS versions and the web client (C-1 to C-10): unknown
types, undefined flag bits and bytes after most messages are ignored safely, with no crash in a
million mutated packets. The traps are in C-8. The ones that matter: two bytes after a Warning's
issue time are read as a start time, and a new message type never settles an old request.

| Id | Change | Cost on the air | What it buys |
|---|---|---|---|
| C-2, SY-2 | The Request's flags nibble says what the app can read; Coverage gains protocol and bundle version bytes | 0 | The bot can answer new apps in new formats without waiting for old builds to expire. The format must be part of the 5-minute radar and sweep windows |
| SY-4 | A written rule for how messages grow: tagged extensions after the last field | 0 | Stops additions colliding. Decide this before the next three rows |
| TX-1 | Packed text as a new type, sent only to an app that asks | -72 % per answer | Section 5.1 |
| TX-7, SY-1 | Not available says why, when to retry and whose request it answers | 0 (6 to 11 B is still one block) | "Nothing active here" is no longer the same code as "no data"; a refusal cannot end another request |
| OF-4 | Forecast night tail: 2 bytes a day in room already paid for | 0 (61 B is still 4 blocks) | Night sky, night rain chance, precipitation amounts |
| OF, verifier | Variable wind and quarter-mile visibility as 3 bits a station after the ages | 0 for a full batch (152 B, 10 blocks) | Variable wind is no longer shown as north |
| RL-1 | Loop: newest picture as today's tile, older ones at 16×16 in the bytes after its tree | -59 % per loop (1,701 to 698 ms) | Section 5.3 |
| AL-2 | Bit-packed alert map on request | National: 8 packets cut to 6.9 complete | The whole country instead of 45 % of it |
| AL-5 | A 4-bit check per Digest entry | +3.5 % per digest | A phone learns it missed a change of area or polygon. Only for lists up to 22 entries |
| C-1, SY-3 | A full Digest is 24 entries, not 25 | Removes the one packet over 157 B | The 20 September build is the only one that would end live warnings; it should have expired about 19 December. Check in App Store Connect |

Spec section 2.2 promises that a bot never sends types 12 to 15. Any new type needs that sentence
changed. Use 13 or later: type 12 was the radar detail tile for a day on 3 October, and six such
packets are in the live log. Type 0 is also free and ignored by every build tested.

## 5. The three format changes

### 5.1 Packed text (additive)

A forecast discussion fills 8 packets (4.4 s) and arrives at a median 17 % of its length. Text is
raw UTF-8, 149 characters a packet.

A dictionary of 4,096 words and phrases with fixed Huffman codes brings text from 8 bits a
character to about 2. Measured with decoders, tables fitted on one day and tested on the next, and
again with the days swapped:

| Answer | Today | Packed | One-packet answers |
|---|---|---|---|
| Forecast discussion (n = 633) | 4,425 ms | 1,179 ms (-73 %) | |
| Outlook (n = 77) | 2,125 ms | 549 ms (-74 %) | 1 % to 75 % |
| Warning text (n = 799) | 2,409 ms | 671 ms (-72 %) | 7 % to 64 % |
| TAF (n = 173) | 839 ms | 403 ms (-52 %) | 32 % to 98 % |
| METAR (n = 518) | 463 ms | 295 ms (-36 %) | |

Or keep 8 packets and carry a median 4,294 characters of a discussion instead of 1,118.

| Complexity | Bits per character (discussion) | Bundle |
|---|---|---|
| Today | 8 | 0 |
| Tier 1: byte codes for tokens, no bit reader (TX-3) | 2.65 | 37 KB |
| Tier 2: 1,024 tokens, Huffman | 2.77 | 7.8 KB |
| Tier 2: 4,096 tokens, Huffman (TX-1) | 2.21 | 41 KB |
| Tier 3: arithmetic coding, best tested (TX-4) | 1.67 | about 439 KB |

Cost: an encoder and table builder in the bot, a bit reader and table lookup in iOS and web, the
request flag, a table number in every packet, and `_GROUP_FIELDS` in the scheduler so `>part` works.
Limits: the table was fitted on one December day. On 19 warning texts from September and October it
still saved 62 %. No discussion from another season was tested, so the table should be refitted on
a year of text before it is frozen. Demand today is three discussions in four days from one user;
the value is more content per answer.

### 5.2 Compact observations (clean break)

Twelve stations take 147 bytes. Of each station's 11.5 bytes, 2 name it and 2 are humidity and
feels-like, which the client can compute exactly (0 of 28,999 differ).

| Layout | Austin's 12 stations | Airtime | Note |
|---|---|---|---|
| Today | 147 B, 10 blocks | 582 ms | |
| Tier 1, explicit 12-bit station ids (verifier) | median 80 B | 376 ms (-35 %) | Recommended form |
| Tier 1, stations implied by a bundle list (OF-5) | median 66 B | 339 ms (-42 %) | A phone whose station table differs by one station rejects the whole batch |
| Tier 2, Huffman (OF-6) | median 50 B | 299 ms (-49 %) | Tables fitted on one winter day |
| Tier 3, arithmetic (OF-10) | 48 B | 287 ms | 12 ms less than Huffman |

Spent on content instead: all 18 Austin stations fit in 7 blocks (439 ms), and 157 bytes hold a
median of 31 stations.

There is no additive way to shrink the hourly batch. Old builds ignore a new type safely and then
get no observations. Sending both formats costs more than today.

### 5.3 Radar (clean break for the picture, additive for loops)

Look at the sheets before deciding. Start with
[`1_austin_z1_wettest.png`](encoding-review-2026-12-23/sheets/1_austin_z1_wettest.png) and
[`pruned_fallback.png`](encoding-review-2026-12-23/sheets/pruned_fallback.png). They all show
"heavy" too rarely, because of the fault in section 3.1.

**The limit today is the quadtree coder, not the packet.** 105 of 772 live tiles went out at
16×16, and such a packet is only about 66 bytes, so more than half of it is empty.

| Option | Airtime on WX-AUS's rain mix | Picture | Compatibility |
|---|---|---|---|
| Today | 341 ms | 7.1 % of source pixels at the wrong level | |
| Prune the tree instead of 16×16 (verifier) | More on the 14 % of tiles that fall back | 40 % to 25 % wrong on those tiles | No wire change |
| RS-4: one quadtree per level, no tables | 317 ms (-7 %) | Fallback nearly gone | Clean break |
| RS-1: same 32×32, 3 levels, fixed-table coder | 285 ms (-16 %); -13 % over all live tiles | Fallback gone | Clean break |
| RS-2: finest of 64/48/32 cells with 6 or 3 levels that fits one packet | 369 ms (+8 %) | 4.4 % wrong; intensity error 9.3 to 6.6 dBZ | Clean break |
| RS-3: up to two packets | 458 ms | 3.9 % wrong | Not recommended: losing either packet loses the picture |
| RS-5: refinement bytes after today's tree | More | Worse on busy tiles (20.5 % to 23.1 % wrong) | Additive, not worth doing |

Answers to the two questions asked before the review:

- **Finer cells or more levels?** Finer cells matter clearly more. The ladder in RS-2 chooses per
  tile. On the wettest Austin tiles it ends at 32×32 with 6 levels, so there it does not cure "too
  coarse". The grid changed between 38 % of consecutive pictures of the Austin tile, which shows as
  a jump in cell size.
- **What the source supports** (RS-8): regional pictures support 64 cells at every zoom. The
  national picture supports 32 at zooms 0 and 1. Never 128. The picture's own scale is one flat
  colour from about 39 to 45 dBZ and from 50 to 55, so levels at 40 or 55 carry nothing.

A table-driven decoder accepts any bytes: today's quadtree decoder refused 100 of 100 packets cut
in half, the new one draws a picture from them. It needs a table number and a check that the data
was consumed.

80 % of radar tiles are broadcasts, so a new type leaves old builds with no radar.

**Loops.** A loop costs what it does because it is five packets, not because the pictures repeat:
using the previous picture saves only 2 to 4 points of loop airtime (RL-3).

| Option | 5-picture loop | Packets | Note |
|---|---|---|---|
| Today | 1,701 ms | 5.0 | 8 % of pictures at 16×16 |
| RL-7: older pictures sent coarse, no wire change | 1,356 ms (-20 %) | 5 | |
| RL-1: older pictures at 16×16 in the tail of the newest tile | 698 ms (-59 %) | 1.56 | Additive. Older pictures draw 1.3 to 1.5 times the real rain area |
| RL-2: packed, table coder, every picture 32×32 | 752 ms (-56 %) | 1.72 | New type, tables in the bundle |

Loops are rare: 7 answers since October, 9.9 seconds of airtime in all, against 226 seconds of
radar pushes. Do not delta-code the push (RL-4: 3-4 %, and it strands phones that just arrived). A
motion vector need not be sent: a phone holding two pictures derives one about as good as the bot's
(RL-6).

### 5.4 Warnings, digest and alert map

| Id | Change | Gain | Compatibility |
|---|---|---|---|
| AL-1 | Bit-packed Warning, several per packet | -22 % of warning airtime over 48 h nationwide (-17 % on a quiet day, -25 % on an outbreak day); a tick with 2 or more warnings goes from 685 to 322 ms | Clean break for broadcasts |
| AL-7 | Compact Digest | 32 entries in 157 B instead of 24; 257 to 239 ms | Clean break; only with AL-1 |
| AL-8 | Huffman or a range coder for the Warning | -28 % and -31 % against -25 % for bit-packing | Not worth the tables |
| AL-9 | Patch message for updates | 195 ms against 226 for a full packed warning | No: a phone that missed the original gets nothing |

Warnings and cancels are 2 % of WX-AUS's airtime in a calm week, so this pays in active weather and
on requests.

## 6. What a clean break would add up to

My arithmetic, applying the verified figures to the 43.0 s/day ledger. The formats were not built
together.

| Change | s/day |
|---|---|
| Observations at -35 % of 15.9 | -5.6 |
| Radar at -13 to -16 % of 8.0 (or +0.7 for the sharper ladder) | -1.0 to -1.3 |
| Forecast header trim (also available as 6 days, no break) | -0.4 |
| Warnings at -22 % of 0.9 | -0.2 |
| **Total** | **about -7 to -8 (-16 to -19 %)** |

For comparison, with no format change: coverage daily and forecast on issuance save 3.4 s/day, and
resends are 6.2 s/day of which the reply delay should remove part.

**How a break would be done** (C-4, C-10): a new `data_type` with its own sequence counter, so old
apps see the bot's v5 traffic without gaps. TestFlight builds expire after 90 days, so the old
format can stop about 90 days after the first build that reads the new one; 1.9.0, uploaded 23
December, ends about 23 March. Sending the whole schedule in both formats meanwhile costs up to
about 33 s/day more. Downloaded web files never expire.

## 7. Recommendation

1. **Now, no wire change:** section 3.1 and 3.2, then 3.3. These are faults people can see, and
   they are bot-only except TX-D3 and the bundle data.
2. **Next, additive:** the growth rule, version and capability signalling, the Not available tail,
   the forecast night tail, then packed text. Refit the text table on a year of products first.
3. **Decide separately:** whether sharper radar and smaller observations are worth one clean break
   under a new `data_type`. If yes, do both in the same break, with bit-packed warnings, and start
   the 90 days as early as possible. If no, the pruned fallback and the heavy-level fix give most
   of the visible radar improvement inside v5.

## 8. Limits of this review

- The journal holds 4.2 days of bot lines, not 12. All app requests in it came from one phone.
- Text products are from 22 and 23 December. Radar pictures are 21 to 24 December plus four
  September days; the live tile log runs from late September. No summer convection, no hurricane,
  no severe outbreak near Austin.
- Delivery is measured at the bot's first repeater and at CoreScope's fixed observers. Nothing is
  known about what phones received.
- New decoders were written and run in JS and Swift for the radar table coder (828 of 828 vectors).
  For text, observations, warnings and loops the decoders are Python only; iOS and web costs are
  estimates from past revisions (C-9).
- The combined figure in section 6 is arithmetic, not a build.
- One finding could not be verified: region scope as an airtime lever (D-10). It needs a live test
  and agreement with the repeater operators.
