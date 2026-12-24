# Verification of the delivery layer

Every script of the reviewer was run again. All its printed numbers reproduce. What changes is how some of them should be read.

Run from `prototypes/delivery-verify/` with `PY="/Users/digitaino/DigitainoMesh & meshwx/radar-audit/.venv/bin/python"; export PYTHONDONTWRITEBYTECODE=1`.

| Finding | Verdict | What changed |
|---|---|---|
| D-1 spacing | corrected | Problem real, but smaller against a fair control. The simulation does not reproduce which packets fail. |
| D-2 app resend ignored | corrected | Defect real. For radar and sweeps the proposed fix returns a refusal, not the answer. |
| D-3 radar 5-minute refusal | corrected | There is a case in the log. A 30 s floor still refuses the app's 10 s resend. |
| D-4 early answers | corrected | Stronger than reported: p = 0.03 once multi-packet answers are left out. |
| D-5 header | confirmed | |
| D-6 version byte | confirmed | Swift decoder now run, not only read. |
| D-7 parity | corrected | "Costs more at every p" holds for one listener only. |
| D-8 echo is not delivery | corrected | Isolated packets do it too: 5 of 43. |
| D-9 budgets | confirmed | |
| D-10 region scope | unverifiable | Cost confirmed (+2.7 %); no measurement of the saving. |
| D-11 dead code | confirmed | Tested by making the functions raise. |
| D-12 172 or 176 bytes | confirmed | |

## D-1 (`verify.py`, `simidx.py`, `floodsim.py 200 0.2`)

The control was 29 data answers, only 4 of them large. The same file holds 17 single-packet text replies with the same reach figure, which were left out.

| Group | n | mean observers | median | heard by 0 or 1 |
|---|---|---|---|---|
| inside a multi-packet answer | 45 | 6.7 | 6 | 44 % |
| single data answers (the reviewer's control) | 29 | 16.4 | 19 | 10 % |
| single text replies | 17 | 12.2 | 16 | 29 % |
| all single, 7 or more blocks | 15 | 12.8 | 15 | 20 % |

Fair comparison for large packets: 12.8 against 6.7. With whole answers as the unit (8 against 15) p = 0.012; the reviewer's test treated the 45 packets as independent.

The simulation says the first packet of an answer is unharmed (0.96) and the later ones drop to about 0.4-0.5. In the log the first packet does badly: mean 4.1 observers of about 20, echoed first time 4 of 8. So 2 s spacing cannot be the whole cause. Leaving too soon after the request (D-4) is one candidate. With capture 0.2 the simulated gain is 0.41 to 0.79 packet reach, and 0 % to 50 % for all or all but one of 8 packets.

Costs left out: spec 19.5 offers `>part` when the newest packet is 15 s old, so at 6 s spacing two losses in a row (18 s) offer a repair while the answer is still arriving. The transmit lock holds other people's answers too, not only warnings; an app gives up after 20 s.

## D-2 and D-3

Confirmed at `main.py:769,784` and `WeatherService.swift:278`; the journal shows both ignored copies. The one at 17:38:48 on 23 December was `>radar 30.279,-97.716`. Had the bot accepted that copy, `_radar_answer` would have found the tile 9 s old and sent reason 4, "you already have it". So:

- D-3's "no case in the log" is wrong; this is one.
- A 30 s floor does not help a resend at 10 s.
- `>wmap` has the same hole (`broadcaster.py:_sweep_is_cooling`); spec 11 says so in words.

A copy of a request (same sender, `ts` and text) should skip the radar window and the sweep cooldown once.

A 7 s gap would have let a 10.3 s resend through for 30 of 34 single-packet answers, 12 s for none, 5 s for 32. The bot's own echo resend leaves 9.5 s (median) after the first send, about when the app's resend arrives, so an unechoed answer would go out three times within a few seconds. The bot should drop its pending echo resend when it answers a copy. The constant also governs `>` requests sent by DM.

## D-4 (`extra.py`)

The reviewer's comparison mixed in the first packets of multi-packet answers. Single-packet answers only: echoed first time 8 of 15 when sent within 0.7 s of a direct request, 17 of 19 otherwise, Fisher p = 0.03. This is one split among several tried, on one phone.

## D-7 (`verify.py`)

Repair airtime per answer at the bot, ms, `>part` alone / parity then `>part`, with repeats that can be lost too and are heard by everyone:

| Listeners | p 0.82, N 8 | p 0.95, N 8 | p 0.95, N 3 |
|---|---|---|---|
| 1 | 1246 / 1562 | 318 / 687 | 123 / 592 |
| 2 | 2338 / 2403 | 629 / 768 | 238 / 614 |
| 3 | 3239 / 3195 | 908 / 894 | 342 / 633 |
| 5 | 4767 / 4437 | 1463 / 1097 | 561 / 662 |
| 10 | 7176 / 6780 | 2620 / 1527 | 1043 / 744 |

Parity breaks even at about 3 listeners who all want an 8-packet answer. With one app user it does not pay today. "Not now" stands.

## D-6, D-11, D-12

- D-6: `main.swift`, compiled with the shipped `MeshWX/*.swift`: a Coverage with one byte added decodes the same; type 12 decodes as unknown.
- D-11: `strip_dead.py <dir>` copies the bot and makes the 3,008 lines of "dead" functions raise. The suite without the two v4 test files: 1,268 passed before; 1,262 passed and 6 failed after. The 6 are v4 encoder tests in `test_core.py` (3) and `test_pfm.py` (3), as the reviewer said. Deleting instead of raising also breaks imports in 37 or more test modules until the import lines are cleaned.
- D-12: `git show <tag>:src/helpers/BaseSerialInterface.h` gives 172 at v1.14.0 and v1.15.0, 176 at v1.16.0 and v1.17.1.

## Missed by the reviewer

- 367 of 368 echoes came through one repeater, ABBA. Every echo figure here is ABBA's link, and that repeater is a single point of failure.
- The app's resend and the bot's own echo resend fall at the same moment (above).
- The sweep has the same refusal hole as radar.
