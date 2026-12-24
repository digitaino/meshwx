# System layer: verification of findings/system.md

Everything re-run from `prototypes/system-verify/` (copies of the reviewer's scripts plus `v6time.py`, `check.py`, `check2.py`), with
`PYTHONPATH=<meshwx repo> PYTHONDONTWRITEBYTECODE=1 radar-audit/.venv/bin/python <script>`; `run_all.sh` repeats the reviewer's set. The iOS builds are the binaries in `prototypes/clients/swift/bin`.

**Result: every script reproduces to the digit.** What changes is framing on SY-1, SY-3, SY-4, SY-7 and SY-12.

| Finding | Verdict | What I found |
|---|---|---|
| SY-1 | corrected | Airtime 0 holds (6 to 11 B are one block). Trailing bytes are ignored by the iOS builds 20 Sep to 23 Dec, web and Python (run). But the journal has **one** requesting phone (44 request datagrams, 20-23 Dec, 6 refusals), so another phone's refusal ending yours has not been able to happen there. The real path is one phone sending `>w <zone>` then `>w <county>` 4-6 s apart with the first answer lost. The four 16:2x requests named bot FFFF; both clients compare the refusal's bot id with the request's, so that pair is not an example of mis-settling. Naming the request does **not** unlock `>radar` over budget: `broadcaster.py` stays silent because reason 4 under `x` means "sent minutes ago". That needs a new reason value (old iOS builds decode an unknown reason as "other") |
| SY-2 | confirmed | 39 to 42 B is 3 blocks; builds read it identically |
| SY-3 | corrected | Run on 7 iOS builds: 24 entries is read as possibly cut in six, and only cbe6c0a9e drops the held warning. "Never happens" is fair: max 17 in 588 simulated city digests (473 not empty), two December days only. The change is the constant, the `digest_entries` limit in `protocol.json` (copied to the clients) and tests in `test_v5.py` and `test_v5_builders.py` that assert 25 and 160 B |
| SY-4 | corrected | The tail works, `begins_before = 0` first is right (run on Swift). But "airtime 0" is false for its first use: a cut marker (0 for the start, tag, one byte) pushes 189 of 1,835 warnings (10 %) up a block. Only cut warnings would carry it. The rule also contradicts SY-1 and SY-2, which append raw bytes: write them as tagged extensions (11 B and 43 B, same blocks). In Observations the ages must be present before any extension |
| SY-5 | confirmed | No bot code passes a Cancel reason; the vector `cancel_expired_early` must go or stay as a decoder test |
| SY-6 | confirmed | 13 of 33 reproduced |
| SY-7 | corrected | See below |
| SY-8 | confirmed | 1.0 B, 0.9 % |
| SY-9 | confirmed | Swift run by me on 3 builds: event 0 goes to `scope` wherever it stands. Python and web: an entry in `entries`. Also: all three lift a *leading* event 0 into scope on an unscoped sweep, which the spec also calls malformed |
| SY-10 | confirmed | No bot, web or iOS code reads the old tables from the file (they exist as Python constants in `meshwx.py`); `space_weather` too. The file is kept by hand, so nothing regenerates it |
| SY-11 | confirmed | But v6 as sketched makes it worse: see SY-7 |
| SY-12 | corrected | Required bundle files are 3.41 MB, not about 4 MB. 146 KB for the indexed tables is right |

## SY-7, the v6 frame

- Round trips hold on all 1,835 warnings at their **real send time** (not only the reviewer's fixed 5 hours): furthest expiry is 4.9 days ahead, so u16 time is safe on this data.
- -13.2 % on warnings reproduces. "Held out" means nothing here: nothing is fitted. By simulated city it runs from **-4.9 % (Denver) to -19.7 % (New Orleans)**; Austin -13.7 % on 9 messages.
- Ledger: with size-matched national packets instead of a flat 8-9 B, 180.6 to 177.2 s (**-1.9 %**). **2.1 s of that is the forecast's 47 to 45 B alone** (41 packets, 1.2 % of the ledger). Sending 6 days instead of 7 is 42 B and gets it today with no format change.
- It is not "the same content". The radar product field shrinks from 6 bits to 4: 16 values with 15 already used. Keeping 6 bits costs a byte and halves the radar gain (-1.2 % to -0.6 %). The Cancel reason and the update bit are dropped, and Coverage's two cut flags become one.
- Decoder "-20 %" compares a decoder with bounds checks against one that omits them. Like for like about **-17 %** (AST nodes 2,045 to 1,692; characters 3,664 to 3,043).
- Cost not mentioned: a packet no longer decodes without knowing when it was received (logs, replays, a phone with a wrong clock by more than 22 days).

Not recommended: agreed.

## Not checked
TestFlight expiry, the sizes of past code changes (`changecost.py`), and the iOS line counts by hand for SY-5 beyond a looser grep (65 lines, 16 files against 59 and 15).

## Swift, which the reviewer did not run
41,023 vectors, tolerance cases, real radar packets and mutations through the 23 December iOS decoder and `v5.py` (`prototypes/clients/diff3.py gen 40000 77`, then `swift/bin/935e197ce canon`): 217 differ. 128 are SY-9, 57 malformed Requests that only `v5.py` rejects, 20 a Warning whose issue time falls before 1970, 12 a Text starting with a byte-order mark, which iOS strips. None affects a packet a bot sends today.
