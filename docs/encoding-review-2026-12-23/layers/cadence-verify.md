# Cadence: verification

Code: `prototypes/cadence-verify/` (copies of the reviewer's scripts plus v1 to v5). Run each from that folder with
`"/Users/digitaino/DigitainoMesh & meshwx/radar-audit/.venv/bin/python" -B <script>.py`; `ledger.py` first. v4 takes about 2 minutes.

**Reproduction:** all six scripts were re-run; every number in the ledger, scenarios, replay, radar, asked and batch tables came out the same. What follows is about what the numbers mean.

## What changed

| Id | Verdict | Point |
|---|---|---|
| CAD-1 | confirmed | -1.9 s/day. Unpriced: a lost daily statement means a 24 h wait. iOS and web both ask `>cov` once per visit when they hold none (WeatherScreenSnapshot.swift:649, WeatherScreenSnapshot.js:749) |
| CAD-2 | confirmed | -1.5 s/day. Unpriced: each forecast now goes out about 2.3 times; on issuance it goes once |
| CAD-3 | confirmed | `v4.py`: mean age 9.6 to 10.8 min at :59 to :02, 12.8 at :05, 28 at :57. "45 of 45 sizes" proves nothing: 12 stations are always 147 B |
| CAD-4 | corrected | The delay is real; it is not a breach of spec 15, which allows one picture per interval |
| CAD-5 | corrected | The comparison is confounded, and the likely cause is another one (below) |
| CAD-6 | confirmed | |
| CAD-7 | corrected | Per-packet shrinking understates text: with the AFD repacked into fewer packets, -6.2 / -11.7 / -18.6 / -30.7 % for 10/20/30/50 % (`v2.py`) |
| CAD-8 | confirmed | In the 4-day window itself, hourly keeps 52 % of radar airtime, not 45 %: -7.6 % |
| CAD-9 | corrected | 15 answers repeated what the last broadcast still covered (below) |
| CAD-10 | confirmed | 774 ms uses a 16 B digest; with the usual 10 B it is 722 |
| CAD-11 | confirmed | Stronger: 268 h of silence, and the portal allows at most 168 |
| CAD-12 | confirmed | |

## CAD-5: asked against scheduled, not batch against single (`v1.py`, `v3.py`)

First-send loss (no repeat heard in 8 s):

| | Lost |
|---|---|
| Scheduled | 33 of 305 = 11 % |
| Asked, one packet | 8 of 34 = 24 % |
| Asked, multi-packet | 18 of 45 = 40 % (against asked singles p = 0.10) |
| 12-23 only: scheduled / asked, text included | 3 of 64 / 17 of 58 |
| Asked, first packet, under 0.7 s after the request | 9 of 18 = 50 % |
| Asked, first packet, later than that | 6 of 24 = 25 % (p = 0.09) |
| Asked, later packet, over 6 s after the last request | 3 of 20 = 15 %, at the same 2 s spacing |

- The reviewer's 12 % "alone" pool is 90 % scheduled packets.
- First packets fail in 4 of 8 batches, and they have no packet before them. Two-second spacing does not explain that.
- `main.py:94` `reply_not_before` delays answers only to relayed requests; one heard direct is answered at once. ABBA repeats that request too, and it takes about 0.2 to 0.25 s of air, so the first answer packet goes out under it. The function's own comment records the same loss for relayed requests (12 of 35 against 0 of 8).
- Try first: the same 1 to 1.5 s delay for direct requests. Bot only. Then test the spacing.
- Counts are small and from one requester; this is a likely cause, not a proven one.
- Saving if batches lost no more than asked singles: about -1.7 %, not -2.9 %.

## CAD-9: repeats (`v5.py`)

The reviewer's 10-minute cut-off hides the pattern. All 15 answered `>o`, `>f` and `>d` asks for home data came while the last broadcast was still inside the client's own freshness limit (70 min, 12 h, 3 h 15 min). The answers cost 1.05 s/day (2.4 %), 1.8 s/day with the requests. The phone had not received those broadcasts, or the user asked anyway; the logs cannot say which. A bot-side refusal would be wrong, because the phone may lack the data.

## Flood multiplier (`v5.py`)

The write-up's "2 to 22 observers, median 17, n=63" leaves out 19 packets seen by exactly one observer. With them: 1 to 22, median 14.5, n=82. Repeaters named per packet run from 1 to 34 (median 5, n=43). So 6x is a median, not a "proven floor"; the floor for one packet is 2x. Relative savings are unaffected; the minutes-per-day figures are rough.

## CAD-4 detail

40 waits from disk to push: 0.1 to 39.9 min, median 9, none negative, which supports the file times. A push takes the newest picture when the 30 minutes are up, and the phase then holds, so the wait persists. The bot does look every minute after that (`executor.py:317-319`).

## Not checked

- CAD-3 against live packet contents: the bot also fills METARs from NWS over the internet (`emwin/fill.py`), which the replay leaves out, so the step near :58 may fall elsewhere on the Pi.
- The cause of the missing adverts: needs the Pi's settings and log.
