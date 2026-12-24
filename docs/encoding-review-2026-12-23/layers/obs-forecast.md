# Observations (type 4) and Forecast (type 5)

Airtime is one transmission from `tools/airtime.py`; multiply by (1 + forwarding repeaters) for the mesh. Everything is measured unless marked *estimated*. All prototype layouts have a decoder and every packet counted was decoded and compared.

## Result

- The biggest problem is not size. The forecast **drops snow, sleet and freezing rain**, and sends **0 mph wind for days 4-7**. Both are bot parser faults, fixable with no wire change.
- Observations: 147 B / 10 blocks / 582 ms an hour for 12 stations. The same readings fit in 65 B (5 blocks, 334 ms mean) with bit-packing alone, 50 B (299 ms) with static Huffman, 48 B (287 ms) with arithmetic coding. Tier 1 gets most of it.
- Humidity and feels-like (24 of the 147 bytes) can be recomputed exactly by the client: 0 of 28,999 readings differ.
- Forecast: 47 B is 2 bytes over a block edge. 44 B, still byte-aligned, saves a block (306 to 254 ms). Huffman reaches 2 blocks (215 ms).
- Free today: 14 bytes after a 7-day forecast and 10 after a 12-station batch cost no airtime.

## 1. Today

| | n | bytes | blocks | ms |
|---|---|---|---|---|
| Observations, Austin | 46 hourly batches | 147, all | 10 | 582 |
| Observations, 60 places x 46 h | 2,760 | median 147, mean 130 | median 10, mean 8.9 | mean 530 |
| Forecast, every PFM point | 36,444 | 47 for 99.7 %, min 22 | 4 | 306 |
| `>o KAUS` | fixed | 21 | 2 | 214 |

The bot's journal agrees: 94 of 101 hourly batches were 147 B (the rest 113-136) and all 34 forecasts 47 B.
Per station 11.5 B plus 9 fixed; per forecast day 5 B plus 12 fixed. Austin has a median of 18 reporting stations inside 120 km, so the 12-station cap leaves 6 out. Across 720 held-out batches, 522 lose at least one station to the cap.

### Field budget, observations (25,299 station readings, bits)

| Field | Wire | Entropy alone | Given nearest station | Given last hour |
|---|---|---|---|---|
| station | 16 | 11.1 | | |
| temperature | 8 | 5.0 | 3.5 | 2.7 |
| dew point (as depression) | 8 | 4.6 | 3.9 | 3.1 |
| direction | 4 | 3.6 | 3.2 | 2.6 |
| sky | 4 | 2.4 | 1.6 | 1.4 |
| wind | 8 | 4.2 | 4.1 | 3.5 |
| gust | 8 | 1.9 | 1.6 | 1.5 |
| visibility | 8 | 1.3 | 1.1 | 0.9 |
| pressure | 8 | 6.8 | 3.4 | 3.2 |
| age | 4 | 1.9 | 1.6 | |
| humidity, feels | 16 | 0 given the rest | | |
| total | 92 | 42.8 | 24.0 + station | 18.8 + station |

These are per-field estimates; fields also inform each other, so they are not a strict floor. An implicit station list costs about 4 B a batch instead of 24 (*estimated* from the coder's bit counts).

### Field budget, forecast (83,909 days, bits)

| Field | Wire | Alone | Given the day before |
|---|---|---|---|
| high | 8 | 5.8 | 4.9 |
| low | 8 | 5.6 | 4.8 |
| PoP | 8 | 2.9 | 2.6 |
| sky | 4 | 2.5 | 2.1 |
| flags | 4 | 0.7 | 0.4 |
| direction | 4 | 2.7 | 2.5 |
| speed | 4 | 1.9 | 1.1 |

About 18 bits a day against 40 on the wire. PoP is a multiple of 5 on all but 9 of 83,909 days.

## 2. Defects (no wire change unless said)

Counts: 155,191 distinct METARs and 36,444 forecasts (254,894 days), 22-23 December, so winter-heavy.

| # | Defect | Measured | Where |
|---|---|---|---|
| 1 | Forecast ignores the rows Snow, Snowshwrs, Sleet, Frzg rain, Flurries, Drizzle. The wintry flag and snow code come only from "blowing snow" in Obvis; the codes it looks for there (IP, ZR, ZL) were not seen in the Obvis rows | 24,531 days had a chance or more of snow or ice in daytime; 21,011 (86 %) went out with neither flag nor code, 8,231 of them as rain. 46 % of forecasts affected | `parser/pfm.py:60-79`, `:896`, `:956-1000`; spec 7 promises sleet and freezing rain |
| 2 | Days 4-7 always say 0 mph: the 6-hourly table gives a class ("Wind char" LT, GN, BZ...), which is not read | 100 % of entries 4 to 7; "windy" can never be set there from the class either | `parser/pfm.py:896`, `:1026` |
| 3 | Mist (BR) matches but sets nothing, so sky code 12 is never sent | 6,015 reports (3.9 %) lose it; 932 go out as "clear" | `protocol/encoders.py:233-240` |
| 4 | FZFG, BCFG and MIFG match no pattern | all 815 lost | same |
| 5 | Vertical visibility (VV) is not read as obscured | 291 sent clear or unknown | `protocol/encoders.py` sky loop |
| 6 | UP, PL, GS and similar match the precipitation pattern but set no code | 1,059 | `protocol/encoders.py:217-229` |
| 7 | Fahrenheit comes from whole Celsius, though 62 % of reports carry tenths (the T group) | 44,663 of 96,228 such reports (46 %) are 1 F or more off, nearly all by 1 | `protocol/encoders.py` temperature branch |
| 8 | Daily PoP is the maximum over the calendar day, so the night before dawn counts, while the low is the night after | 3,057 of 27,988 days (11 %) show the previous night's higher PoP | `parser/pfm.py:1167` |
| 9 | Dense fog "F+" sets no fog flag; cloud code "BK" reads as clear | 38 of 96 F+ days; about 3,200 BK values in the raw rows | `parser/pfm.py:929`, `:969`, `:980` |
| 10 | Wire: variable wind is sent as north | 3,331 reports (2.1 %), against 8,435 real norths | spec 6 documents it |
| 11 | Wire: visibility truncated to whole miles | 8,138 (5.2 %) lose a fraction; 1/4 mile and 3/4 mile look the same | spec 6 |
| 12 | Wire: pressure outside 29.00-31.54 is dropped | 2,381 (1.5 %), the deep lows | spec 6 |

Defects 1, 2, 8 and 9 sit in the shared downsampler, and 3 to 7 in the shared METAR parser, so the typed text replies inherit whichever of these fields they print.

Neither the iOS app nor the web client displays the forecast wind byte (searched, no view reads it), so defect 2 is invisible today and 7 of the 47 bytes are unused. Show it or drop it in a break.

**Timing (cadence, for that reviewer).** The hourly job starts where its timer lands and drifted from :42 to :09 over four days. The mean age of an Austin reading at sending is 11 min if sent at :03 and 35 min at :43 (60 places: 12 and 37). Based on product time stamps, not dish arrival, so leave a few minutes of margin.

## 3. Observations: alternatives

Tables fitted on 22 December, 30 places; reported on 23 December, 30 other places plus Austin. Every layout keeps the 4-byte header, drops humidity and feels, and adds VRB, visibility below a mile (16 steps) and pressure 28.00-33.10 inHg.

**Same 12 stations** (n = 586 batches):

| Layout | Tier | Bytes median / p90 / max | Blocks | Mean ms | Saving |
|---|---|---|---|---|---|
| today | | 147 / 147 / 147 | 10 | 582 | |
| 0: today without humidity and feels, byte-aligned | 0 | 123 fixed | 8 | 490 | 16 % |
| A: packed fields, 12-bit station | 1 | 101 / 106 / 108 | 6-7 | 435 | 25 % |
| **B: implicit stations, base + width columns** | 1 | 65 / 72 / 77 | 4-5 | 334 | 43 % |
| C: static Huffman against the nearest station (1,473 table entries) | 2 | 50 / 57 / 64 | 3-5 | 299 | 49 % |
| D: arithmetic coding (2,929 entries) | 3 | 48 / 57 / 64 | 3-5 | 287 | 51 % |
| P: D plus last hour's batch | 3 | 42 / 55 / 77 | 2-5 | 274 | 53 % |

Layout 0 does not gain VRB, fractions or pressure range. P buys 2 points and makes every batch undecodable for a late joiner or after one loss: rejected. In-packet adaptation bought nothing (287 ms).

**Stations that fit** (median, range in brackets; 232 lists out to 400 km; the count field stops at 31):

| Budget | 45 B | 61 B | 77 B | 93 B | 109 B | 125 B | 157 B |
|---|---|---|---|---|---|---|---|
| today | 3 | 4 | 5 | 7 | 8 | 10 | 12 |
| A | 4 | 7 | 9 | 11 | 13 | 15 | 19 |
| B | 7 (5-10) | 11 (9-15) | 14 (12-18) | 18 (14-24) | 21 (17-28) | 25 (19-31) | 31 (25-31) |
| C | 10 (7-14) | 15 (11-20) | 20 (15-27) | 25 (19-31) | 29 | 31 | 31 |
| D | 11 (7-15) | 16 (11-22) | 21 (14-29) | 26 (18-31) | 31 | 31 | 31 |

**All reporting stations inside 120 km:** Austin (median 18) takes B median 99, max 103 B (7 blocks, 439 ms); C median 70, max 77 (5 blocks, 347 ms). Over all 720 batches B averages 415 ms, C 353, D 343, against 557 today, and none loses a station (today 522 do).

**How B names stations.** 12 bits name an anchor station; then one bit per bundled station in distance order from it says whether it is in the batch. It needs no Coverage message. If a phone's `stations.json` or `index.json` orders stations differently, readings would land on the wrong airport, so an 8-bit check of the ids is included; it catches 255 of 256 mismatches. Distances use integer arithmetic so all platforms agree, but the cosine rounding must be specified exactly.

**One station (`>o`).** Layouts A to D reach one block for at most 37 % of reports. A dedicated 72-bit record (time as 12 bits of minutes, depression 6, gust above wind 5) is exactly 13 B: 162 ms instead of 214 (24 % less), and held 6,229 of 6,229 sampled reports. Few such requests appear in the journal, so the total saving is small. The substitute-station rule needs no change: the answer already names its own station.

**Additive option.** A 13th station packed after the ages, behind undefined flag bit 1, makes 156 B: still 10 blocks (n = 1,695). Python and JS decoders read the first 12 unchanged; the Swift decoder only checks a minimum length (read, not run).

## 4. Forecast: alternatives

Fitted on 22 December; reported on 23 December on points not used for fitting (n = 4,000).

| Layout | Tier | Bytes median / p90 / max | Blocks | Mean ms |
|---|---|---|---|---|
| today, 7 days | | 47 / 47 / 47 | 4 | 306 |
| issued as u16, `first` and `n` in one byte | 0 | 44 | 3 | 254 |
| 35 bits a day | 1 | 39 | 3 | 254 |
| Huffman against the day before (763 entries) | 2 | 27 / 29 / 32 | 2 (95 %) | 215 |
| arithmetic | 3 | 25 / 27 / 31 | 2 (99 %) | 214 |
| **richer: 14 half-days** with own PoP, weather, wind, amount | | | | |
| **additive: today + 2 B a day after the list** (night sky, night PoP, day and night amount) | 1 | 61 | 4 | **306** |
| fixed 29 bits a half-day | 1 | 59 | 4 | 306 |
| Huffman (1,021 entries) | 2 | 37 / 40 / 44 | 3 | 254 |
| arithmetic | 3 | 33 / 37 / 42 | 3 (97 %) | 253 |
| **3-hourly steps, first 2.5 days** (median 20 steps) | | | | |
| fixed (size computed, no decoder written) | 1 | 65 / 70 / 70 | 4-5 | 338 |
| Huffman (754 entries) | 2 | 36 / 39 / 46 | 3 | 254 |

A new 3-hourly message in a free type is additive: Python and JS were checked to report an unknown type 12 as unknown, and the Swift switch does the same. A 6-day forecast (0.2 %) would move from 3 to 4 blocks with the tail.

## 5. Additive or clean break

There is no additive way to shrink the hourly batch. A compact batch in a new type is ignored safely by old builds, but they then get no observations; sending both costs more than today (582 + 334 ms). Treat it as a clean break, or a short overlap while testers update.

| Id | Change | Tier | Compatibility | Bot TX per day |
|---|---|---|---|---|
| | today: observations 24 x 582, forecast 8 x 306 | | | 14.0 s + 2.4 s |
| OF-1, 2, 3 | fix the parsers | 0 | no wire change | same |
| OF-4 | forecast night tail | 1 | additive | same |
| OF-5 | compact observations, layout B | 1 | clean break | 8.0 s (12 stations) or 10.5 s (all 18) |
| OF-6 | same with Huffman | 2 | clean break | 7.2 s or 8.3 s |
| OF-7 | forecast header trimmed | 0 | clean break | 2.0 s |

Recommendation: fix the parsers now; add the forecast tail; if a v6 happens, take layout B and the trimmed forecast header. Huffman saves a further 0.8 s a day at 12 stations for a 1,473-entry table that third parties must match exactly. Tier 3 is not worth it here.

## 6. Limits

- Two winter days. Entropies, tables and the snow counts will differ in summer. Escapes keep any value encodable, but Huffman sizes could grow; layout B has no trained tables.
- The 60 places are Austin plus random cities over 50,000 people; sparse rural coverage is under-represented.
- Snow, amount and wind-class content in the richer layouts comes from the prototype's extended parser, not from the bot.
- Swift was read, not run.
- The corpus METARs are the dish's only. The live bot also fills in from the internet, so its station counts may be higher.
- PFM and METAR parsing do not use pyiem, so the known header problem did not arise.

## 7. Reproduce

From `encoding-review/prototypes/obs-forecast/`, in this order (intermediate data goes to a scratch cache; set `OBSFC_CACHE` to move it):

    ./run.sh baseline_obs.py   # section 1, observations
    ./run.sh baseline_fc.py    # section 1, forecasts (about 3 min)
    ./run.sh defects.py        # section 2
    ./run.sh obs_codecs.py     # section 3 (about 4 min)
    ./run.sh fc_codecs.py      # section 4, previous-night PoP
    ./run.sh entropy.py        # field budgets, age by minute, 13-byte single station
    ./run.sh additive.py       # 13th station, layout 0 sizes, JS decoder check, job minute
