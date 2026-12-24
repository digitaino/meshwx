# Alerts layer: Warning, Cancel, Digest, Coverage, Area sweep

Measured 2026-12-23 on 3,017 warning-class products from the dish (12-22 00:42Z to 12-24 01:00Z). Airtime is one
transmission by the bot, from `tools/airtime.py`; multiply by (1 + repeaters) for the mesh.

## Short answer

1. **Pack the Warning and put several in one packet.** Plain bit-packing halves it (61 to 31 B mean) and cuts its airtime
   25%. Batched, every broadcast tick fits one packet (258 ms against 394) and a `>w` answer with several alerts drops from
   2.26 packets / 650 ms to 1.01 / 298 ms. Clean break for broadcasts.
2. **Repack the Area sweep.** Today a national `>wmap` spends 8 packets and still drops 55% of the areas. Bit-packed it
   carries all of them in 6 to 7 packets with 20% less airtime. Can be additive, because sweeps are only sent on request.
3. **Three things need no format change:** stop re-sending a warning only because it has started; send Coverage less often;
   fix the Connecticut counties.
4. **Harder coding is not worth it here.** On Warnings, static codes plus bundle tables buy 3 more points and a range
   coder 6. The one place a range coder pays is the national sweep (4 packets instead of 7).

Scale: on the live Austin bot this layer is small. Over the 4.1 days of journalled sends it was 84 packets, 19.0 s of
170.6 s of data airtime (11%): Coverage 5.1%, Digest 3.9%, Warnings and Cancels 2.2%. The gains matter in active weather
and on requests, not on a quiet day in Austin.

## How it was measured

- `sim.py` replays the products through the bot's own lifecycle tracker, entry builder, fingerprint and `warning_message()`
  on the 2-minute tick, for the whole country and for 120 km circles round 12 cities.
- **Check against the live bot:** the Austin circle gives the same sends and the same byte sizes as the journal for the
  period (WI.Y.FWD.7 48 B, TO.A.HGX.732 90 B, SV.A.HGX.737 118 B, SV.A.EWX.737 58 then 38 B, and so on). A national sweep has 553 entries
  at 12-22 23:00Z; the bot logged 526 at 23:37Z.
- Codes and models are fitted on 12-22 and reported on 12-23 onward. Every prototype except the patch message has a
  decoder, and every packet was round-tripped with no failures (warnings also decoded as if heard 3 days late).
- **pyIEM caveat solved.** The files end lines with CR CR LF. `read_text()` turns that into blank lines, which causes "Could not
  locate AFOS Identifier". Read as bytes (as the bot does), 2,666 of 3,017 parse. The rest are mostly SPS products (329) and
  SPC outlooks (18).
- Limits: two days in December, with a severe outbreak on the Gulf coast and winter weather elsewhere. No hurricanes and no
  summer pattern. Warnings issued before 12-22 and not reissued are missing. The tracker applies products in arrival order.
  The mix of kinds (new, update, repeat) is the national one. Circles overlap no real bot except Austin.

## What it costs today

Nationwide, 48 h:

| Kind | n | median B | p90 | max | mean blocks | mean ms |
|---|---|---|---|---|---|---|
| New | 1,019 | 45 | 101 | 140 | 3.91 | 299 |
| Update | 816 | 42 | 81 | 138 | 3.63 | 286 |
| Life-safety repeat | 272 | 73 | 117 | 129 | 5.38 | 367 |
| Cancel | 260 | 8 | 8 | 8 | 1 | 162 |

Every warning fitted one packet. No polygon was thinned. The area list was cut in 9 of 1,835 (all tornado watches), and
nothing on the wire says so.

Bytes per warning (new and update, mean 51.1): header 4, identity 4, expiry 4, tags/hail/wind 3, polygon 16.6, areas 16.7,
issue time 2, start 0.7. The tags are all zero in 1,237 of 1,835. All polygon coordinates are on NWS's 0.01 degree grid, while the
wire carries 0.0001 for the first vertex and 0.001 for the rest. 99.6% of expiries are multiples of 15 minutes.

Digest, 12 circles every 3 h (156 digests): 0 to 17 entries, mean 257 ms. The 25-entry cut and the 160-byte exception were
never reached; only a national bot would hit them. Coverage: Austin 39 B / 254 ms; other cities 43 to 138 B.

## Proposals

### AL-1 Compact Warning, several per packet (clean break, tier 1)

Held-out sends, n = 1,392, including the 4-byte header:

| Coding | Complexity | median | p90 | max | mean B | mean ms | airtime |
|---|---|---|---|---|---|---|---|
| v5 | | 54 | 105 | 140 | 61.1 | 322 | |
| **T1 bit-packed** | 1 | 29 | 51 | 66 | 31.3 | 242 | **-25%** |
| T2 static codes, bundle UGC lists | 2 | 25 | 42 | 56 | 26.9 | 231 | -28% |
| T3 range coder, trained model | 3 | 21 | 41 | 54 | 24.3 | 221 | -31% |

T1 is lossless against what v5 carries and never cuts the area list. Mean bits: identity 29, times 32, tags 6, polygon 62, areas 48.
Layout (`enc1`/`dec1` in `w6.py`): event 7, office 8, etn 14; expiry as a 12-bit count of 15 minutes (or 16-bit minutes),
resolved against the clock over a 42-day window; one bit when there are no tags; polygon at 0.01 degree with one bit width per
axis; areas grouped by state with Exp-Golomb gaps, counties halved because their numbers are odd.

Batched, with one length byte per warning (`batch.py`):

| | v5 packets / ms | T1 one each | T1 batched |
|---|---|---|---|
| Broadcast ticks, 12 circles, n = 320 | 1.23 / 394 | 1.23 / 293 | 1.00 / 258 |
| `>w <area>` answers, n = 10,618 | 1.30 / 371 | 1.30 / 286 | 1.00 / 238 |
| of those, 2 or more alerts, n = 2,489 | 2.26 / 650 | 2.26 / 504 | 1.01 / 298 |

Old builds ignore an unknown type whole, so sending this instead of type 1 would hide warnings from them. Ship decoders first,
switch the bot when testers have updated. Answers alone could be additive if the request says it understands the new type.
Cost: bot encoder and builder, Swift and JS decoders, new vectors, one spec section. Risks: a lost batch loses several
warnings; the expiry needs a phone clock right to within days.

### AL-2 Packed Area sweep (additive on request, tier 1)

National, 9 snapshots on 12-23 and 12-24, mean:

| Coding | Warnings and watches: packets / ms | With advisories: packets / ms |
|---|---|---|
| v5 as sent | 8 / 4,657, **55% of areas dropped** | 8 / 4,657, **74% dropped** |
| v5 without the cap | 16.4 / 9,410 | 27.8 / 15,949 |
| AL-4 bridged runs, no cap | 12.7 / 7,185 | 21.8 / 12,544 |
| **S1 bit-packed, no table** | **6.8 / 3,740, complete** | 11.3 / 6,309, complete |
| S2 over the bundle's UGC list | 5.3 / 2,947 | 8.9 / 5,027 |
| S3 range coder with a neighbour table | 4.0 / 2,147 | 6.8 / 3,716 |

By state (warnings and watches), v5 to S1: TX 400 to 252 ms; TX+OK 577 to 286; FL+GA+AL 1,709 to 629 (3.2 packets to 1.3);
CA 720 to 333; NY 407 to 254. Every packet decodes alone. S1 with advisories still needs 11 to 12 packets nationally, so the
8-packet cap would still cut it; S2 needs 8 to 9.

Additive route: a new type (12) sent only when the request asks for it. Old builds keep `>wmap` and type 10.
S1 orders by state, not severity, so a cut must drop whole severity levels first.

### AL-3 Do not re-send a warning because it has started (no wire change)

`warning_fingerprint` includes the start (`v5_builders.py:375`). When a continuation drops a start that has already passed,
the fingerprint changes and the whole warning is flooded again. Spec 17.3 has the phone keep the start it holds, so
nothing on screen changes. 125 of 816 updates nationwide (4.5% of Warning and Cancel airtime); 20 of 130 in the circles (3.8%).
Fix: ignore the start once it is past.

### AL-4 Bridge sweep runs over numbers that do not exist (additive, no format change)

If no real zone or county lies between two runs of one event, send one run. Within the same 288 entries a national sweep keeps 62%
of areas instead of 45% (36% instead of 26% with advisories). Old builds draw it correctly but over-count areas in the map list. A stopgap
if AL-2 waits. **Not for the Warning's area list:** iOS marks an alert "not sure it covers" when it names an area without an
outline (`WeatherAlerts.swift`, `unoutlinedWithinReach`), and the gain there is small (3.78 to 3.01 runs).

### AL-5 A check nibble per Digest entry (additive)

A Digest repairs a missed Cancel or expiry change, but not a missed change of area, tags or polygon: 343 of 1,017 events had one. Append
4 bits per entry after the list; a phone whose copy differs asks `>w <identity>`. Old decoders ignore the tail. Cost 257 to 266 ms
per digest (+3.5%). Within 157 bytes the list then holds 22 entries. Sizes are measured; the client logic is not built. The check should be taken
over the Warning's bytes as sent, so nobody has to re-encode; a cut area list would then differ between a broadcast and a `>w` answer.

### AL-6 Coverage: less often, then smaller

Coverage never changes between restarts, yet costs more airtime in Austin than all warnings (34 packets, 8.7 s, 5.1% of data
airtime). Every 12 h instead of 3 h saves three quarters of that, about 3.8% of the bot's data airtime (estimated from the measured
total). `>cov` still answers a new phone at once. In a clean break, T1 packing takes Austin from 39 B / 254 ms to 19 B / 214 ms and Jacksonville from
138 B / 541 ms to 48 B / 306 ms. The office list can go: it follows from the zones for all 12 cities. Sending only the circle
(10 B, 162 ms) failed for Austin once its centre was rounded to 0.01 degree; not recommended.

### AL-7 Compact Digest (clean break, tier 1)

With the AL-5 check included: 239 ms mean against 257 today, and 32 entries in 157 B instead of 24. Worth doing only alongside AL-1.

### Looked at and not recommended

- **T2/T3 for Warnings.** 3 and 6 points more airtime for tables or a trained model in three languages.
- **Patch message for updates.** 195 ms mean against 226 for a full T1 warning (v5: 286). Size only, no decoder built. A
  full copy also repairs a phone that missed the first; a patch does not.
- **Leave out counties the polygon implies.** The phone's own outlines give exactly NWS's list for at most 633 of 851
  (74%, overlap over 1%). The exact-match form saves 0.6 B on average.
- **Simplify polygons in v5.** At 0.01 degree: 5.6% less airtime on polygon warnings, but p90 of 1.1% of the warned area is lost.

## Defects

- **D1 Connecticut counties cannot be drawn or named.** `client_data/counties.json` and `counties.geojson` hold the new planning
  regions (CTC110 to CTC190); NWS still issues the old counties. Seen: FL.W.BOX.20, 21 and 22 with CTC003, CTC007, CTC011. A tornado
  watch, which has only counties, would have no place at all there. Eight zones are also missing: AZZ571, AZZ576, CAZ116 to
  CAZ120, NVZ026.
- **D2 A polygon that shrinks with the same vertex count is never sent.** The fingerprint counts vertices
  (`v5_builders.py`, `len(w.get("vertices") or [])`). 66 changes in 51 events; 62 changed more than 10% of the area. Phones
  keep warning places NWS has released. Newly warned area was at most 2.5%. Fixing it adds about 66 updates to 816.
- **D3 `_decode_warning` accepts a polygon with n = 0** (`v5.py`, `_need(... 6 + 4 * (n - 1))`): an 18-byte packet decodes to one point at
  0,0 with bytes read past the end. Swift and JS check the length but also accept n = 0 as a one-point polygon. Reject n < 3 in all three.
- **D4 Spec section 12 is out of date.** It says about 125 active alerts and five packets for a national `>wmap`. These days had 330 to
  380 alerts and needed 15 to 19 packets.

## What a phone needs after missing packets

The Warning is the only full statement. The Digest says which identities exist and when they end, and is what ends a warning after a
missed Cancel. The sweep is for other places and carries no identity, so it cannot repair a held warning. The three do
not duplicate each other much in Austin; the real gap is AL-5. Special Weather Statements have no identity, so they
are never a Warning or Digest entry: a mean of 5.8 were active nationwide (max 11, air quality alerts included), visible only in `>wmap all`.

## Reproduce

From `encoding-review/prototypes/alerts/`. Run `sim.py` first (about 2 min, writes `data/`), and `baseline.py`, `w6.py` in any order after it.

| Command | Gives |
|---|---|
| `./run.sh load.py` | parse counts |
| `./run.sh sim.py` | the replay |
| `./run.sh baseline.py` | sizes, byte budget, cuts, causes of updates |
| `./run.sh explore.py` | grid, expiry and tag distributions |
| `./run.sh live.py` | airtime on the live bot, T1 bit budget |
| `./run.sh w6.py` | AL-1 codecs, derived counties |
| `./run.sh batch.py` | AL-1 batching |
| `./run.sh sweep6.py` | AL-2 |
| `./run.sh starts.py`, `./run.sh updates.py` | AL-3, patch, polygon simplification |
| `./run.sh runs_stat.py`, `./run.sh sweepstat.py` | run counts, CT county codes |
| `./run.sh digest_cov.py` | AL-5, AL-6, AL-7 |
| `./run.sh defects.py` | D1 to D3, AL-4 share kept |
