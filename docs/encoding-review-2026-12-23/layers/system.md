# System layer: MeshWX v5 as one design, seen by a third-party implementer

Everything here re-runs with `encoding-review/prototypes/system/run_all.sh` (about 1 minute; needs `node`; reads the repos and writes only to `$TMPDIR`). It reads two files made by other reviewers: `../cadence/ledger.json` and `../alerts/data/sim.pkl`.
Airtime is one transmission by the bot, from `tools/airtime.py`.

## 1. Short answer

1. **The published documents are good enough.** A decoder for all 11 types, written from the spec before opening any code, matched **27 of 27 vectors on its first run**. It is about 130 lines (`spec_decoder.py`).
2. **Uniformity alone does not justify a v6.** A clean, regular v6 with the same content saves **1.7 % of airtime** on the measured 101 hours (180.6 s to 177.5 s). It makes the decoder about 20 % smaller. Warnings gain most: 13 % (15 % held out).
3. **The complexity is not in the bytes.** The iOS decoder is 595 lines; the iOS weather rules behind it are 12,798. The rules worth removing exist because the wire leaves something unsaid.
4. **Four fixes cost no airtime and break no build**: name the request in a refusal, state version and capabilities in Coverage, end the 25-entry Digest, and define how messages may grow.
5. If the content reviewers' repackings are adopted, put them in a new `data_type` with the v6 rules of section 6. If they are not, stay on v5.

## 2. Primitives today

| Primitive | Forms in v5 | Reason for the difference |
|---|---|---|
| Absolute time | u32 minutes (6 types); u32 **seconds** (Request); `HHMM` UTC text (radar loop) | Seconds make a request unique. `HHMM` is there because the request is text |
| Relative time | u16 minutes **before** expiry (issue, start); u16 minutes **after** `now` (Digest); 10-minute nibble **before** `ts` (ages); 4-minute units (`feed_health`); half-day ids counted in **local** time (Forecast) | Each was added in a different revision |
| Area run | 4 B `state+county bit7, start u16, run u8` (Warning, Coverage); 4 B `event, state<<1+county, start10+run6` (Sweep) | None. The spec says "decode them with different code". The sweep form without the event is 3 B |
| Coordinate | i24 at 0.0001° (Warning start, Coverage); i16 deltas at 0.001° (polygon); whole degrees i8/i16 (Radar); decimal text (requests) | None for the first two. All 1,835 real warnings are on a 0.01° grid |
| Place index | u8 office, u16 station, u16 point (0xFFFF = none), 7-bit state | Sizes fit the tables. Fine |
| List | u8 count first (Warning, Digest, Observations, Forecast, Coverage); runs to the end of the packet (Sweep, Text, Request) | Saves a byte, but those three can never grow |
| Fragment | Text: group, idx, total at 5-7; Sweep: at 8-10, with a flag in bit 7 of `total`; radar loop: none, matched by `taken` | Added separately |
| "Incomplete" | Text bit 0; Sweep bit 0; Coverage bits 0 and 1; Digest: guess from count >= 24; Warning: **not said** (client guesses from 0, 6, 12 or 30 runs, spec 19.3) | None |
| Flags nibble | Source in bits 2-3 of seven types, always 0 in three, and part of the reason code in Cancel | Cancel came before source |
| Unknown | -128, 127, 255, 15, 0xFFFF, 0 ("none"), or no value at all (wind direction) | Partly the field ranges |
| Refusal | One ASCII letter; `w` stands for 3 requests, `s` for 3, `x` for radar | Letters ran out at revision 11 |

### Exceptions an implementer must know

| # | Exception | Spec | How it can go |
|---|---|---|---|
| 1 | Digest of 25 is 160 B, past the send limit, no echo | 2.1, 5 | bot constant, now (SY-3) |
| 2 | Digest of 24 or more may be cut | 5, 17.3 | stays; a flag bit in v6 |
| 3 | Cancel flags are a reason, not a source | 2.3, 4 | v6 |
| 4 | Cancel reasons 1 and 2, never sent, with a 6-hour "awaiting replacement" state in six places | 4, 17.3, 18.8, 19.1, 20.4 | wording (SY-5) |
| 5 | Warning start has no flag, found by length | 3.4 | v6 |
| 6 | Because of 5, unknown bytes after the issue time are read as a start | 3.4, 2.5 | wording (SY-4) |
| 7 | Warning area cut is not said | 3.5, 19.3 | extension tail or v6 |
| 8 | Warning `update` bit "informational and not reliable" | 3 | wording |
| 9 | Observations with or without ages; 13 or 12 stations | 6 | wording: ages always |
| 10 | Wind direction 0 = north, calm or variable | 6 | v6 |
| 11 | Forecast half-day form, never sent, with a detection rule | 7 | wording (SY-5) |
| 12 | Text subject 7 never sent | 8 | wording |
| 13 | Two area-run records | 3.3, 12.1 | v6 |
| 14 | Sweep `total` bit 7 = scoped | 12 | v6 |
| 15 | Sweep event 0 = a scope entry, or malformed elsewhere | 12.3 | v6 |
| 16 | Coverage n=0, k=0 = "unknown", not "everywhere"; 0,0 radius 0 = no centre | 10 | wording at best |
| 17 | Radar coarse and partial: two grids, plus cells that are 0 but unknown | 13.2 | radar reviewers |
| 18 | Radar `taken` may be the issue time, unsaid | 13.3 | radar reviewers |
| 19 | Letter `x` for radar | 9 | SY-1 |
| 20 | `>radar` over budget is silent, every other request is refused | 13.4, 14.4 | SY-1 makes it unnecessary |
| 21 | Text replies matched to requests **by their words** | 19.3 | new Text type or v6 |
| 22 | In a Request, `seq` and `bot` mean something else and `ts` is seconds | 11 | v6 at most |

Ten can go or shrink with wording, a bot change or SY-1 (1, 4, 6, 8, 9, 11, 12, 16, 19, 20). The v6 prototype removes seven more (2, 3, 5, 7, 13, 14, 15). 10, 21 and 22 need a further decision; 17 and 18 belong to the radar layer.

## 3. Trying to implement it

`spec_decoder.py` was written from the spec, `protocol.json` and the vectors. Then `fuzz.py` ran 40,500 mutated packets through it, `v5.py` and the web client.

- **No disagreement on a valid packet** that matters to a user. `v5.py` and the web client decode identically; they differ only on unknown types (same meaning) and on malformed Requests, which `v5.py` rejects as section 11 says.
- Swift was read, not run by me; the clients reviewer runs it (`prototypes/clients/swift`).

Where the spec was not enough:

| Id | Gap | Evidence |
|---|---|---|
| SY-D1 | **An event-0 sweep entry after an alert**: spec 12.3 says ignore it. `v5.py:1734` and `MeshWXDecoder.js` (decodeAreaSweep) return it as an alert entry with event 0; `MeshWXDecoder.swift` (decodeAreaSweep) puts it in `scope`, on any packet, scoped or not. Three behaviours, none the spec's. No bot sends it | `facts.py`, `fuzz.py` |
| SY-D2 | **Absent lists.** The appendix does not say that a Warning without areas decodes to `areas: null`. My decoder returned `[]`. No vector has a warning without areas | `fuzz.py` |
| SY-D3 | **13 of 33 plausible mistakes pass all 27 vectors** (`mutants.py`). Not covered: a start to be ignored; no areas; flood source; flood damage; the update bit; Coverage cut flags; the advisories flag; `total` bits 4-6; event 0 without scope; radar zoom 2-3; radar south of the equator (Guam is north, so harmless today); non-ASCII text; Cancel reasons above 3. Six or seven new vectors close these | `mutants.py` |
| SY-D4 | **`protocol.json` has a trap.** Outside `v5` it keeps old tables with the same names and other numbers: top-level `text_subjects` has `general` 6, v5 has 8; `space_weather` 1 against 2. The spec warns, but the file is 13 % old tables | `facts.py` |
| SY-D5 | **A refusal can settle somebody else's request.** `WeatherService.swift:1320` and `WeatherService.js:1162` give a refusal to the oldest pending request with that letter to that bot. Refusals are flooded to everyone, so another phone's refused `>f` ends yours. The app also sends `>w <zone>` and `>w <county>` 5 s apart, both letter `w` (journal, 23 Dec 16:22:08 and 16:22:14, both refused) | read in both clients; not reproduced on the air |
| SY-D6 | Spec 18.7 says not to show the data source as a badge of its own; iOS shows a source line on forecasts, warnings and radar (`WeatherForecastSection.swift:57`, `WeatherAlertDetailView.swift:253`, `WeatherRadarView.swift:396`). Change one of them | read |
| SY-D7 | Four requests on 23 Dec (16:21:58 to 16:22:14) named bot `FFFF`, which spec 19.2 forbids a client. The current app source has no call that does it, so I cannot say what sent them | journal |

## 4. Additive proposals (old builds keep working)

Tolerance was checked by the clients reviewer on seven iOS builds (20 Sep to 23 Dec) and the web client: types 12-15, extra flag bits, and trailing bytes on every type but Text and Request are accepted. The web and Python results I confirmed with `fuzz.py` and `facts.py`.

### SY-1 A refusal says which request it refuses
Not available grows from 6 to 10 bytes: the first two bytes of the sender's key and the low 16 bits of the request's `ts`.
- **Airtime: none.** 6 B and 10 B are both one block, 162 ms.
- Fixes SY-D5 for new clients. Ends the letter problem (`w` x3, `s` x3, `x`). `>radar` over budget can be refused like the rest.
- A request by channel text or DM has no such `ts`: send zeros.
- Cost: about 10 lines in the bot (pass the request into `not_available`, about 30 call sites or one wrapper), 10 to 20 in each client, one vector.

### SY-2 Coverage says what the bot speaks, a Request says what the phone reads
- Coverage: after the runs, protocol revision, bundle version, capability bits. 39 B to 42 B, same 3 blocks, 254 ms. (The delivery reviewer proposes one byte, D-6; the same idea.) A Coverage of exactly 157 B must drop a run.
- Request: the flags nibble is undefined and the bot ignores it (`v5.py:1517`). Use it for "newest format I read", 0 = v5.
- **What this buys**: compact replies to a new phone can start at once, without waiting for old builds. The cost: an old build listening cannot use that answer.
- It does not help broadcasts. Those switch only when old builds are gone, or go out twice (about 35 s a day more, delivery reviewer).

### SY-3 End the 25-entry Digest
`MAX_DIGEST_ENTRIES = 24` in the bot. Every iOS build since 3 October treats 24 as possibly cut (`digestMayBeCutAt`, build 3e45b485a on). Only the build of 20 September (cbe6c0a9e) waits for 25: it would end warnings a cut list left out. TestFlight builds stop working 90 days after upload, so that build should have expired about 19 December. **Check in App Store Connect first.** No airtime in practice: the alerts reviewer saw no digest above 17. It removes one exception from the spec, the bot and the echo logic.

### SY-4 Define how a message grows
Section 2.5 says trailing bytes are ignored, not how two later additions can be told apart. Rule: after the last field, extensions of `[tag:4 | length:4][bytes]`.
- In a **Warning**, `begins_before` must be written first, as 0 when there is no start; otherwise two new bytes are shown as a start (`facts.py` proves it).
- First uses: "area list was cut" in a Warning, the fields of SY-2.
- Text, Request and Sweep cannot take it. A new Text type should carry a count and a request tag from the start.

Free room before the next block, live sizes (median): Forecast 14 B, Observations 10, Refusal 7, Warnings 7, Coverage 6, Radar 6, Cancel 5, Digest 3, Text and Sweep 0 to 2.

### SY-5 Withdraw what no bot sends
By wording only: Cancel reasons 1 and 2 and the "awaiting replacement" state; the half-day forecast; Observations without ages; Text subject 7; the update bit. The upgrade state alone is 59 lines mentioning it in the iOS app across 15 files. New implementers skip all of it; existing clients can delete it when convenient. The alerts reviewer should confirm nobody wants the upgrade reason first: sending it properly is the other option.

### SY-6 Close the gaps
Seven vectors for SY-D3, one sentence each for SY-D1 and SY-D2, and the old tables out of the shipped `protocol.json` (check that the v4 code paths do not read them).

### Considered and dropped
- **Marking Text answers through `group`** (a hash of the request instead of a `seq`): free, but the same question asked twice in 10 minutes would mix an old and a new reply. Rejected.
- **Binary requests**: a request averages 224 ms and cannot go below 214 ms with the sender and time it carries today. Nothing to win, and typed text must keep working.

## 5. Type space and growth

What runs out first:
1. **Flag bits**: Warning, Sweep and Radar have none left. This already forced exceptions 5 and 14. Free: Digest 2, Forecast 2, Observations 1, Text 1.
2. **Refusal letters**: 13 used, two shared by three requests. SY-1 ends this.
3. **Radar product**: 15 of 64 used. Not a limit.
4. **Types**: 11 used, 0 unusable, **4 left (12-15)**, and the spec gives them to third-party experiments. Type 12 was on the air for a day (6 radar packets, 3 October); no iOS build checked decodes it. If the content reviewers' ideas are all adopted as new types, the four go in one revision.
5. Text subjects (9 of 256), events and bundle indices: no pressure.

Cheapest extension: **reserve type 15 now as "extended", with the real type in byte 4**. No cost to anything that exists. One more byte costs 1.1 % airtime if every packet carried it (41 of 468 gain a block). The spec should take 12-14 back from "experiments".
A second `data_type` (0xFF11) costs nothing per packet and old clients drop it whole, but it needs **its own `seq` counter**: if it shared one, old clients would count a gap for every packet. Types 12-15 do not have this problem, because every client reads their header.

## 6. Clean v6: what it would standardise

Prototype with decoder: `v6.py`. Same content as v5, byte-aligned, tier 1, no new tables.

| Rule | v6 |
|---|---|
| Header, 4 B | `seq`, `bot`, then type 4 bits, source 2, **cut 1, fragment 1**, the same in every type |
| Fragment, 2 B, only when flagged | group; idx and total in one byte. One rule for Text, Sweep and anything else |
| Time | one u16, minutes mod 65536, resolved to the nearest instant (±22 days); all others relative to it |
| Area run, 3 B | one record everywhere; a Sweep entry is an event plus that record |
| Coordinate, 4 B | 0.01°; polygon steps i8, or i16 when needed |
| Lists | always counted, so every message but Text and Request can grow |

Sizes, all round-tripped (766 radar packets really sent, 1,835 national warnings, vectors at ±20 days of clock offset, 9,000 random bodies):

| | n | v5 median / p90 / max | v6 | blocks | airtime |
|---|---|---|---|---|---|
| Warnings, all | 1,835 | 44 / 93 / 140 | 33 / 59 / 109 | 3.78 to 2.94 | -13.2 % |
| held out, 23 Dec | 1,135 | 51 / 101 / 140 | 36 / 63 / 109 | 4.16 to 3.14 | -15.2 % |
| with polygon | 739 | 65 / 109 / 137 | 43 / 66 / 109 | 4.99 to 3.59 | -18.8 % |
| Radar tiles | 766 | 68 / 130 / 161 | 66 / 128 / 159 | 5.15 to 5.05 | -1.2 % |
| Forecast | 41 | 47 | 45 | 4 to 3 | -16.8 % |
| Observations | 116 | 147 | 145 | same | 0; **or 13 stations instead of 12** |
| Coverage | 36 | 39 | 34 | 3 | 0 |
| Digest | 53 | one warning: 16 | 14 | 2 | 0 (misses the threshold by 1 byte) |
| Sweep, Text, Cancel, refusal | | | 0 to 1 B less | same | 0 |
| **The 101 h ledger** | 468 | 180.6 s | 177.5 s | 5.77 to 5.64 | **-1.7 %** |

Radar and warnings exact; ledger Warnings by an estimated 8 to 9 B less, the rest by exact field arithmetic.

**Where uniform costs**: nothing lost a block here. A type and flags byte each (5-byte header) would cost 1.1 %. Sweep counts and the time field are paid for by the smaller fragment header.

**Varints**: 1.0 B a warning, 0.9 % of warning airtime. 32 % of tracking numbers are 128 or more. Not worth a second integer format.

**Code**: decoder body 3,819 to 3,043 non-blank characters (-20 %). Exceptions removed: seven of 22 (section 2).

**What a clean break costs** (lines added by past revisions, clients reviewer's `changecost.py`): a new type cost about 600 to 770 codec lines per client, 250 in the bot, plus 1,650 to 1,960 test lines per client. A full v6 touches all 11 types, so expect more than that per codebase; this is an estimate. The old codec must stay until old builds expire (90 days on TestFlight).

**Combined with the content reviewers.** The v6 rules are the frame. The gains are theirs: the alerts reviewer's bit-packed Warning reaches -25 % (held out, repeats included) against -15 % here (held out, without repeats).

## 7. The bundle as a lever

- **On the wire only because the bundle or client does not derive it**: Coverage zone runs for a circle bot (5 runs, 20 of 39 B, computable from `zones.json`, though not when the operator adds zones); humidity in Observations (1 of 11 B a station; from rounded temperatures it would be off by a percent or two, estimated); a county list the polygon already implies (alerts reviewer).
- **0xFFFF points**: free on the answer, but the request is 32 B (`>f lat,lon`, 3 blocks) against about 20 B (`>f 304`, 2 blocks).
- **Version rules**: append-only tables work and cost nothing on the wire. They also say nothing: a bot cannot know whether a phone has an entry, and a phone cannot tell a new bot from a corrupt index. SY-2 fixes the first half.
- **Compression tables are different.** A code table cannot be appended to: a phone with the wrong one gets nonsense, not an unknown index. Freeze a table for good under its own type or subtype, or spend a byte on its version.
- **Room**: the required files are about 4 MB, of which the tables the wire points into are under 150 KB. A few hundred KB of code tables would not be noticed. What they buy is measured in the text and alerts reviews: on Warnings little (3 points), on text most.

## 8. Ranking of structural changes

Gain x confidence / cost, over the four goals.

| Rank | Change | Tier | Airtime | More per packet | Fewer lost answers | Simpler | Cost |
|---|---|---|---|---|---|---|---|
| 1 | SY-1 refusal names its request | additive | 0 | - | yes: no false "not available" | yes | small |
| 2 | SY-2 version, bundle, capability; request format level | additive | 0 itself; lets compact answers start | - | - | yes | small |
| 3 | SY-6 vectors and three sentences | none | 0 | - | - | yes | small |
| 4 | SY-5 withdraw what is never sent | wording | 0 | - | - | yes | none to small |
| 5 | SY-3 Digest of 24 | bot | 0 | - | slightly (echo heard) | yes | one constant |
| 6 | SY-4 growth rule, type 15 reserved | wording | 0 | uses 5 to 14 free bytes | - | yes | none |
| 7 | v6 as the frame for repacked content | clean break | -1.7 % alone | 13th station | - | yes, -20 % decoder | large |
| - | v6 for tidiness only | clean break | -1.7 % | | | | **not recommended** |

## 9. Limits

- The ledger is 101 quiet December hours of one bot with one app user. The warnings are two national days.
- I ran the Python and web decoders, not Swift.
- The 90-day TestFlight expiry is Apple's rule, not read from this account; upload dates are taken from the beta-notes commits.
- The brief's "772 radar tiles" are 766 of type 11 and 6 of the withdrawn type 12.
