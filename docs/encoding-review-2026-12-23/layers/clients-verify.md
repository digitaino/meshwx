# Clients layer: verification

23 December 2026. All seven iOS versions were rebuilt from the reviewer's sources, which match `git archive` of the named commits. Every script was re-run in
`prototypes/clients-verify/`, with new seeds where a seed mattered.

## Verdicts

| Id | Verdict | What I got |
|---|---|---|
| C-1 | confirmed | 160 to 154 B, 11 to 10 blocks, 633 to 582 ms. 3 Oct, 1.5.2, 1.7.1, main and web keep the held warning with 24 entries; 20 Sep removes it. Web tags 09-21, 09-29, 10-01 use `>= 25`. No airtime effect in the journal: no scheduled digest had more than 4 entries |
| C-2 | corrected | Bits are free, but the bot needs more than a per-request choice. See 1 |
| C-3 | confirmed | 39 to 41 B, 3 blocks, 254 ms |
| C-4 | corrected | 27.3 s/day leaves out resends, so it is not "at most". See 2 |
| C-5 | confirmed | 214 cases give identical output on all seven versions and web |
| C-6 | confirmed | Client table tests check the bundle version and radar loop block, not `limits`. Nine JSON files identical |
| C-7 | confirmed | 766/766 on 1.7.1, main and web, and also on 1.3.0 b3, 1.5.2, 1.6.2, 1.9.0. Free space differs, see 3 |
| C-8 | corrected | Trap 1 is far worse than 49 of 256. See 4 |
| C-9 | corrected | Counts reproduce. The range decoder has no end check. See 5 |
| C-10 | confirmed | Dates are commit dates, as the reviewer says; only 1.9.0 has a written upload date |
| C-D1 | confirmed | 665 of 1,026 differences with seed 77; 199,997 of 201,023 agree |
| C-D2 | confirmed | 7, 84 and 40 packets with seed 77. No trap in 1,000,000 packets (seed 4242, five versions), none in 100,000 on web |
| C-D3 | confirmed | All four comments are as described |

## Corrections

1. **Reading level (C-2).** The bot refuses the same tile of the same picture for 300 s, whoever asks (`protocol/broadcaster.py:411`), and scheduled tiles count
   too (`schedule/executor.py:315`). If a new-format tile goes out, an old phone asking for it within 5 minutes gets "rate limited" and no picture. The area sweep has the
   same window (`_sweep_is_cooling`). The level must be part of both keys, and then both formats can go out: the saving is not free when old and new phones share a mesh.
   A radio that cannot send a datagram falls back to a DM (`WeatherService.swift`, `channelRequestsUnavailable`), which has no flags nibble: treat it as level 0.
2. **Dual sending (C-4).** Scheduled first sends are 27.3 s/day. The same journal has 59 resends worth 5.7 s/day (scheduled and answers together), so a full double schedule
   costs up to about 33 s/day. Those are transmissions at the bot; every forwarding repeater adds its own. The window was calm: 14 packets from the warnings job in 4.19 days, so 2.5 s/day for warnings and
   digests is not a storm figure. With only those doubled, old builds get no new observations, forecast or radar for the 90 days.
3. **Radar tail (C-7).** On all 766 tiles: 83% have 2 or more free bytes in the last block, median 7. Median tile 68 B, so 89 B remain to 157; 89% of tiles have room for 32 B or more. Anything past the
   free bytes costs 51 ms per block. No tile has a spare byte today (cutting the last byte breaks 766 of 766), so length alone does mark a tail.
4. **Warning tail (C-8, trap 1).** 49 of 256 comes from a sample warning issued 50 minutes before its expiry. For one issued 6 hours or more before, 255 of 256 one-byte values
   (high byte 0) show a false start, on iOS and web. The `0x0000` rule still removes it.
5. **Entropy decoders (C-9).** Line counts and 4,000 of 4,000 reproduce. The range decoder reads zeros past the end, so it cannot see a short packet: with the last byte cut, 2,000 of 2,000 streams
   returned a wrong answer without an error. With 2 bytes appended, 335 of 2,000 decoded wrongly. A range-coded field needs a length or must come last, and gives up the
   additive tail that the quadtree has. Static Huffman does not have this problem.

## Missed

- **Type 0 is free too.** Not used by the spec, ignored whole by all seven versions and web. Unlike a new `data_type` it shares `seq` without a false gap.
- **Batch size has a meaning.** Both clients read an Observations packet with more than one station as the bot's schedule and one station as an answer
  (`WeatherStateReducer.swift` `isScheduled`, `WeatherStateReducer.js:1081`). A change that splits batches must not leave a packet with one station.
- **A longer Warning can lose detail.** The bot sheds vertices and areas to fit one packet (`v5_builders.py:466`), so a new field takes room from the outline on large warnings.

## Reproduce

    cd "/Users/digitaino/DigitainoMesh & meshwx/encoding-review/prototypes/clients-verify"
    export PY="/Users/digitaino/DigitainoMesh & meshwx/radar-audit/.venv/bin/python"
    export PYTHONPATH="/Users/digitaino/DigitainoMesh & meshwx/meshwx" PYTHONDONTWRITEBYTECODE=1
    ./swift/build.sh; "$PY" entropy/test.py; "$PY" tail_range.py
    "$PY" hooks.py        # edited: the four iOS versions the reviewer did not try
    "$PY" checks.py       # Warning tail by lifetime, slack on all tiles
    "$PY" slack.py; python3 changecost.py
    "$PY" diff3.py gen 200000 77 > /tmp/p.txt             # then as in clients.md section 10
    NOW_MIN=29900000 swift/bin/884c5bde7 fuzz 200000 4242 < base.txt; node js/harness.mjs fuzz 100000 4242 < base.txt

Web codec, reducer and service tests: 522 of 522 in a copy, since deleted. Swift tests were not run.
Resend airtime: `sent data again` lines in `journal.txt.gz`, sizes through `tools/airtime.py`.
