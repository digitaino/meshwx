# Clients: what the shipped decoders accept, and what a change costs

Measured on 23 December 2026 with the real client code. Seven iOS versions (six that match beta notes, plus today's
`main`) were extracted from git and compiled; the web client was run from the repo. Nothing in either repo was written.

"Measured" means run. "Read" means taken from the source. "Estimated" is said where it applies.

## 1. The additive boundary

Every live client tolerates more than the spec promises, with a few exact traps. One table per question.

### 1.1 Free space per type (measured on iOS 1.3.0 b3, 1.5.2, 1.6.2, 1.7.1, 1.9.0, `main`, and the web client)

| Type | Flag bits old clients ignore | Bytes after the last field | Other free values |
|---|---|---|---|
| 1 Warning | none, all 4 used | **Yes, but only behind the start slot** (1.2, trap 1) and only with the issue time present | `flood_damage` 3: no damage tag shown |
| 2 Cancel | none, the nibble is the reason | yes | reasons 3 to 15 all remove the warning |
| 3 Digest | 0, 1 | yes | |
| 4 Observations | 1 | yes, after the age nibbles | |
| 5 Forecast | 0, 1 | yes | |
| 6 Text | 1 | **no**: read as text, or the whole chunk dropped | unknown subject: stored, not shown |
| 7 Not available | 0, 1, 2, 3 | yes | reasons 5 and up: "other" wording, request settles |
| 8 Coverage | 2, 3 | yes, after the runs | |
| 9 Request (app to bot) | 0, 1, 2, 3 (the live bot ignores them) | **no** | |
| 10 Area sweep | none | **no**: 1 to 3 bytes ignored, 4 or more become entries | `total` bits 4, 5, 6 |
| 11 Radar | none | **yes, after the quadtree** | `product` 15 to 63: mosaic name left out |
| 12 to 15, and 0 | whole message ignored | | see 1.3 |

Flag bit numbers are bit positions. Types 2, 7, 8, 9 carry no data source, so bits 2 and 3 are free on 7, 8 and 9.
Length: both decoders have no upper limit (`MeshWXDecoder.swift:40`, `MeshWXDecoder.js:684`). 158 to 166 bytes decode.

**Radar tail.** All 766 tiles with hex in `radar_audit.jsonl`, padded with random bytes to 165, decode to the same picture
on iOS 1.7.1, iOS `main` and web: 766 of 766 on each. A refinement layer behind today's quadtree is therefore additive.

### 1.2 Traps: where a client is stricter than spec 2.5, or a value carries meaning

1. **Warning tail is read as a start time.** Two bytes after the issue time are the start if `0 < value < issued_before`
   (`MeshWXDecoder.swift:122`, `.js:267`). Of 256 stray values tried, 49 showed a false "from ..." time. Writing `0x0000` first when
   there is no start removes it: 0 of 256. A new Warning field costs its size **plus 2 bytes** on a warning with no start.
2. **A digest of 24 or more means "maybe cut"** (`WeatherStateReducer.swift:683`, `.js` `applyDigest`). A change that fits more
   entries keeps working, but old clients then never end a warning expiring after the last one listed.
3. **Area lists of 0, 6, 12 or 30 runs mean "maybe cut"** when matching `>w <county>`
   (`WeatherService.swift:1482`, `WeatherService.js:1339`). If the bot starts cutting at any other length, old clients no
   longer accept the answer, wait 10 s and resend: one extra Request and one extra answer.
4. **An answer in a new type does not answer an old request.** `>radar` is settled only by type 11 for the same tile
   (`WeatherService.swift:1538`). Send a new type only to a request that asked for it (section 5).
5. **Text wording is matched.** `METAR`, `TAF`, event names and state codes in the reply settle the request (spec 19.3).
   Abbreviating or compressing text inside type 6 breaks this and shows garbage.
6. **A second forecast or batch in the old type replaces the first.** Extra detail cannot ride as a second message of the same type
   unless replacing is wanted. For radar, a fine tile does replace a coarse one with the same `taken`; the reverse is ignored.
7. **A new event code shows without a name and never notifies.** iOS label "unknown (#200)" (`MeshWXTables.swift` `eventLabel`),
   rank 10 (`WeatherAlerts.swift:127`), and `WeatherAlertGate.delivery` returns nil. Ship the bundle first, then send the code.

### 1.3 Unknown types

Ignored safely on every build. The header still counts: `seq` advances, so no false gap; the bot counts as heard; a resend is a duplicate.
A warning, a type 12 and another warning in sequence store both warnings with no gap. The traffic screen lists it as other data.
Types 12 to 15 are promised to third parties by spec 2.2, so using one needs a spec line.

### 1.4 Values outside today's range (measured)

| Input | iOS and web |
|---|---|
| Unknown office, state, station, point | stored; label "unknown (#n)" or no name, areas with no state are unplaced |
| Polygon of 0, 1, 2, 31 or 37 vertices; 31 or 37 runs; run 0 | stored |
| 26 digest entries, 14 or 15 stations, 15 or 30 periods, 25 offices, 39 sweep entries | stored whole |
| 0 stations, 0 periods | stored empty, harmless |
| Text or sweep `total` 0, 9, 12, 255, or index past the total | stored, never complete |
| Radar south 100 or west 400 | stored (defect C-D5) |
| Radar bounds not inside the grid, tree cut short | dropped whole |
| Text with invalid UTF-8 | dropped whole |
| Any message shorter than its counts | dropped whole |

Crash risk: none found. 1,000,000 mutated packets through five iOS builds (decoder and reducer, traps on) and 100,000 through the web
client: no trap, no unexpected exception. The iOS screen code was read, not fuzzed.

## 2. Conformance

201,023 packets (1,023 real, vector and hand-made, 200,000 mutated) through bot, iOS `main` and web, every field compared:
**200,005 identical (99.5 %)**. The 1,018 others have five causes, none reachable from today's bot:

| n | Cause | Where |
|---|---|---|
| 652 | Event-0 sweep entry behind a real one: iOS takes it as scope; bot and web keep it as an alert. Spec 12.3 says ignore it, so all three differ from the spec | `MeshWXDecoder.swift:433`, `.js:539`, `v5.py:1759` |
| 215 | Request text over 40 bytes: bot refuses, clients read it. Intended | `v5.py:1539` |
| 85 | Issue time before 1970: iOS wraps to a future time and drops it, bot and web go negative | `MeshWXMessage.swift:376`, `.js:259` |
| 59 | Text starting with a byte-order mark: both clients strip it, bot keeps it | `MeshWXDecoder.swift:322`, `.js:129` |
| 7 | Polygon with 0 vertices: bot needs 4 bytes fewer, then reads short | `v5.py:766` vs `.swift:145` |

Vectors: the iOS and bot vector files are byte-identical, and so are the nine JSON bundle files compared. Web codec, reducer and service tests: 522 of 522 pass in
a copy. Swift tests were read, not run: they check every vector both ways.

## 3. Written three times

- **Generated once, copied:** the bundle and vectors. No drift.
- **Hand-copied:** every offset, limit, flag, sentinel, request letter and the severity rule, in `v5.py`, `MeshWXWire.swift`, `MeshWXWire.js`. The clients load only
  versions, events, names, sky codes and the radar names and levels from `protocol.json`; its `limits` and `record_sizes` are checked by the bot's tests only.
- **Drifted, on purpose and commented:** client maxima are for 165 bytes, the bot's for 157: sweep entries 38 / 36, stations 14 / 13, with ages 13 / 12,
  offices 24 / 22, text 157 / 149, radar cells 153 / 145.
- **Stale comments:** `MeshWXMessage.swift:502` says 21 bytes per station (11); `MeshWXDecoder.swift:27` and `.js:7` say eight reserved types (four).

## 4. What a change costs

Lines added by past changes, from git (`changecost.py`). Vectors and bundle left out.

| Change | Codebase | Codec | Rules / bot | Screens | Tests | Strings |
|---|---|---|---|---|---|---|
| Flag bits (rev 7) | iOS | 147 | 194 | 106 | 464 | 262 |
| | bot | 156 | 270 | | 485 | |
| 2-byte trailing field (rev 12) | iOS | 64 | 85 | 81 | 498 | 90 |
| | web | 82 | 91 | 151 | 491 | 33 |
| | bot | 29 | 69 | | 86 | |
| New type (rev 11, radar) | iOS | 606 | 761 | 798 | 1,961 | 1,223 |
| | web | 773 | 228 | 1,348 | 1,652 | 374 |
| | bot | 252 | 1,254 | 244 | 527 | |

By class (estimates, scaled from the above):

- **(a) Field after a counted list:** about 40 to 90 codec lines per codebase, 1 or 2 vectors. Additive.
- **(b) New type:** 250 to 800 codec lines, plus matching, storage and a screen. Additive if asked for.
- **(c) New value of a field:** bundle and table only, 0 to 20 lines. Additive, bundle first.
- **(d) Changed layout of a type:** the codec cost of (b) without the screen, about 100 to 300 lines per codebase, and both layouts kept during the change. Clean break.
- **(e) Entropy decoder, measured:** static Huffman 17 lines Swift, 14 JS. Binary range decoder, static or adaptive, 22 Swift, 14 JS. Both decoded
  4,000 of 4,000 random streams from one Python encoder. The decoder is small; the cost is the shipped tables, the vectors, and choosing contexts the same way in every language.
  Tables become part of the wire: a changed table is a changed format, unlike an appended index.
- **(f) Bundle table:** append-only is safe (1.4). A client cannot learn its bundle is old; it sees an index past its table. A bot cannot learn it either.

**A third implementer** writes a decoder of about 400 lines (Swift 410, JS 457, bot 366, field types not counted). Per type, Swift / JS code lines:
Warning with polygon and runs 78 / 81, Radar 76 / 79, Observations 43 / 41, Area sweep 37 / 43, Forecast 33 / 41, Digest 22 / 31, Coverage 18 / 18, Text 15 / 13,
Request 14 / 13, Cancel 7 / 10, Not available 7 / 9.
The bytes are the small part: state, matching and service rules are 2,597 code lines on iOS and 3,386 on the web. Hardest to get right, in order:
applying a Digest (cut rule, area rule, 2-minute rule), matching a Text reply to its request, gaps against restarts, sweep scope and assembly, and the two run layouts
(Warning `kind<<7|state`, sweep `state<<1|kind`).

## 5. Versioning

Nothing on the air states a version. Three free places exist:

1. **Request flags nibble (app to bot): 0 bytes, 0 ms.** The live bot ignores all 16 values (measured), and other phones drop Requests. An app writes the
   level it reads; the bot answers in the newest form that level allows. It covers answers only: a listener who never asks stays invisible.
2. **Coverage tail (bot to app): 2 bytes, 0 ms.** Protocol and bundle version after the runs: 39 to 41 bytes, still 3 blocks, 254 ms. Old clients ignore it.
3. **`data_type` for a clean break: 0 bytes, 0 ms.** v6 on, say, 0xFF11. Old clients drop it before decoding (`WeatherService.swift:722`, `WeatherService.js:465`), so nothing can be
   misread, and all 16 type numbers and the header are free. It needs its own `seq` counter, or old clients see a gap at every v6 packet. The live bot already sends 0xFF1E test packets
   on stock firmware.

**Staged cut-over.** The schedule sent 27.3 s of airtime a day at the bot (4.19 days, no resends): observations 13.9, radar 6.3, forecast 2.5, coverage 2.1, digest 1.6,
warnings 0.9. Sending all of it in both formats adds at most the same again, less whatever v6 saves. Doubling only Warnings, Cancels and Digests adds about 2.5 s a day. Answers need no doubling with item 1.

**Room already paid for** (`slack.py`, scheduled packets with at least 2 bytes free in the last block): coverage 100 %, forecast 100 % (14 free), observations 99 %, digest 97 %, warnings 93 %, radar 86 %.

## 6. What is in the field

| Build | Notes committed | Digest rule | Issue start (rev 12) | Radar loops | Expires (90 days) |
|---|---|---|---|---|---|
| 1.3.0 radar build | 20 Sep | **25** | no | no | about 19 Dec, gone |
| 1.3.0 build 3 | 3 Oct | 24 | yes | no | about 1 Jan |
| 1.5.2, two builds | 17 Oct | 24 | yes | yes | about 15 Jan |
| 1.6.2 | 30 Oct | 24 | yes | yes | about 28 Jan |
| 1.7.1 | 24 Nov | 24 | yes | yes | about 22 Feb |
| 1.9.0 (1) | uploaded 23 Dec | 24 | yes | yes | about 23 Mar |

Upload dates are inferred from the beta-note commits, except 1.9.0 (`docs/UPSTREAM_SYNC_1.9.md:409`). 90 days is TestFlight's limit on a build, from general knowledge,
not from the repo. App Store Connect is the place to confirm both.

- All wire features are in TestFlight. Only the 23 December page redesign (`62262a8ce`, `935e197ce`) is not.
- **So a build lives at most 90 days, and a clean break can be finished about 90 days after the first build that reads v6.**
- **The web client never expires.** It is a downloaded file. Tags 2026-09-21, 09-29 and 10-01 still read only 25 as cut; both 10-17 tags read 24. How many copies exist is unknown.
- In the journal window one sender made all 44 Requests. How many phones only listen is not known.

## 7. Proposals

| Id | Change | Tier | Gain |
|---|---|---|---|
| C-1 | Full Digest at 24 entries, not 25 | additive | 160 to 154 B, 11 to 10 blocks, 633 to 582 ms, and its echo can be heard. Seldom used: 36 digests in the window listed 0 to 4 |
| C-2 | Reading level in the Request flags nibble | additive | 0 ms; lets answers use new formats without breaking old phones |
| C-3 | Protocol and bundle version after Coverage's runs | additive | 0 ms |
| C-4 | A clean break goes out under a new `data_type` | clean break | 0 ms; no misreading; frees the header |
| C-5 | Spec 2.5: add the table in 1.1 and the traps in 1.2 | none | stops accidental breaks |
| C-6 | Generate the constants from `protocol.json`, or test the clients against it | none | removes one hand copy per change |

C-1 was tested: with 24 entries and a held warning left off the list, every build from 3 October on and the web client keep it; the 20 September build removes it.
The risk is an old web file, and only with 24 or more warnings active in the area.

## 8. Defects

| Id | Defect | Effect |
|---|---|---|
| C-D1 | Stray event-0 sweep entries handled against spec 12.3 in all three | none today |
| C-D2 | `v5.py:335`: reason for 25 no longer holds for TestFlight builds | costs C-1 |
| C-D3 | Polygon count 0: bot and clients need different lengths | none today |
| C-D4 | iOS fingerprint is a re-encode (`WeatherStateReducer.swift:266`), so two packets with one `seq` that differ only in ignored bytes count as copies. The web hashes decoded fields and sees an ignored flag bit, but not tail bytes | only when a `seq` is reused at once |
| C-D5 | Radar tiles off the globe are stored (`WeatherBotState.swift` `isOnWireLattice` checks whole degrees only) | forged packets only |
| C-D6 | `sweepScope`: iOS takes scope from any packet, web from packet 0 only (`WeatherStateReducer.swift:940`, `.js` `storeAreaSweep`) | none today |
| C-D7 | Stale comments (section 3) | misleads an implementer |

## 9. Not done

- Swift tests were not run, and iOS screens were not fuzzed. The second 1.5.2 build was not compiled; its reducer adds the future-time rules that 1.6.2 also has.
- Upload dates and tester counts were not checked in App Store Connect; web download counts were not checked.

## 10. Reproduce

    cd "/Users/digitaino/DigitainoMesh & meshwx/encoding-review/prototypes/clients"
    export PY="/Users/digitaino/DigitainoMesh & meshwx/radar-audit/.venv/bin/python"
    export PYTHONPATH="/Users/digitaino/DigitainoMesh & meshwx/meshwx" PYTHONDONTWRITEBYTECODE=1
    ./swift/build.sh                                             # compiles the seven versions in swift/src
    "$PY" cases.py > cases.txt                                   # section 1
    for c in swift/bin/*; do $c matrix < cases.txt > swift/matrix-${c:t}.txt; done
    node js/harness.mjs matrix < cases.txt > js/matrix-web.txt; python3 summarize.py
    "$PY" hooks.py                                               # radar tail, Warning tail, Request flags
    "$PY" digest24.py > /tmp/d.txt; swift/bin/884c5bde7 matrix < /tmp/d.txt; node js/harness.mjs matrix < /tmp/d.txt
    "$PY" diff3.py gen 200000 1 > /tmp/p.txt                     # section 2
    swift/bin/935e197ce canon < /tmp/p.txt > /tmp/s.txt; node js/canon.mjs < /tmp/p.txt > /tmp/w.txt
    "$PY" diff3.py cmp /tmp/p.txt /tmp/s.txt /tmp/w.txt
    swift/bin/884c5bde7 fuzz 100000 7 < base.txt; node js/harness.mjs fuzz 100000 7 < base.txt
    python3 changecost.py; "$PY" entropy/test.py                 # section 4
    "$PY" slack.py                                               # section 5

Web tests: copy `meshwx/web` without `node_modules`, `meshwx/docs/meshwx_v5_vectors.json` and `meshwx/meshcore_weather/client_data` to a scratch folder, keep the layout, and run
`node --test test/MeshWX*.test.js test/WeatherStateReducer*.test.js test/WeatherService*.test.js` there.

`cases.txt` names flag tests by mask (1, 2, 4, 8). Versions: cbe6c0a9e 1.3.0 radar build, 3e45b485a build 3, bf262e776 1.5.2, 6df94dc50 1.6.2, 884c5bde7 1.7.1, 4195ee02e 1.9.0, 935e197ce `main`.
