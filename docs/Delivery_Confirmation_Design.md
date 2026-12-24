# Delivery confirmation and retransmit: design

2026-09-15. Implemented the same day (commit 6af542e and the CoreScope
rule fix that followed). Everything under "facts" was
checked against the v1.17.1 firmware source, the meshcore-py library in the
venv, real packets on scope.digitaino.com, or the live radios. From "The
system" on, this describes the code as of 4387a71 (checked 2026-09-15).
The DM part was rewritten later that day for the request and reply rules
(section "DM requests and replies").

## Where we are

> The state before 6af542e. MeshWX v5 (ad6dc24) has since retired the v4
> frames, FEC parity and beacons mentioned here.

The bot never checks whether anything it sends was heard.

- Channel replies (flood on the text channel): `send_chan_msg`, fire and
  forget (`radio.py: send_channel_message`).
- DMs: `send_msg`, fire and forget. The firmware answers with the ack code
  it expects and a suggested timeout, and the recipient's ACK later arrives
  as `PUSH_CODE_SEND_CONFIRMED` with the round-trip time. The bot ignores
  both (`radio.py: send_dm`). meshcore-py already ships
  `send_msg_with_retry` (wait for the ACK, retry up to 3 times, reset a
  stale direct path to flood after 2).
- Binary broadcasts and beacons: fire and forget. v4 frames carry FEC
  parity for some products, which helps with corruption, not with a
  packet nobody repeated.

A person in a chat app who hears no repeat of their message sends it
again. The bot should do the same, with a budget.

## Facts the design rests on

1. **The node reports every packet it hears, including repeats of its own.**
   `Dispatcher::checkRecv` calls `logRxRaw` before the packet is parsed and
   before the seen-table check; the companion's `MyMesh::logRxRaw` pushes
   `PUSH_CODE_LOG_RX_DATA` (0x88) whenever serial is connected, no flag. So
   when a repeater repeats our packet, the app layer drops it as already
   seen but the RX log still delivers it, with SNR, RSSI and the path bytes
   (which repeater carried it). Verified live: the Mac bot's companion radio
   (v1.14.1) has published 654k RX-log packets to scope.digitaino.com as
   "Digitaino Central Observer". This settles the old note that companion
   firmware was silent: it is not.
2. **The packet hash ignores header and path.** `Packet::calculatePacketHash`
   is SHA-256 over the payload-type byte and the payload, first 8 bytes. An
   echo therefore has the same hash as what we sent. CoreScope's `hash`
   field is exactly this value (checked on real packets).
3. **We can compute the bytes we send.** A channel packet payload is
   `sha256(secret)[0] || HMAC-SHA256(secret, ct)[:2] || ct` where `ct` is
   AES-128-ECB(secret) over `timestamp(4, LE) || flags(1) || "name: text"`
   zero-padded to 16 bytes. Verified by decrypting real public-channel
   packets from CoreScope with pycryptodome, which is already installed as a
   meshcore-py dependency. The node gives us the secret (`get_channel`,
   already used by the portal) and the name; `send_chan_msg` lets us choose
   the timestamp. So the bot knows the hash of a reply before it sends it.
4. **Every MeshCore node dedupes by that hash.** A retransmission with
   identical bytes is dropped by every node that already has it and
   accepted by every node that missed it. Nobody sees the message twice.
   That is exactly the semantics we want, and it is why the retransmit must
   reuse the same timestamp. (Firmware marks packets seen on transmit but
   never refuses to transmit one; only reception is filtered.)
5. **DMs have an end-to-end signal.** `MSG_SENT` returns `expected_ack` and
   `suggested_timeout`; the recipient's ACK arrives as `EventType.ACK` with
   that code and the round-trip milliseconds.
6. **Airtime.** US preset (SF7, 62.5 kHz, CR 4/5): 30 B ≈ 160 ms, 60 B ≈
   240 ms, 110 B ≈ 390 ms, 170 B ≈ 570 ms. One retransmit doubles the cost
   of one reply, and only when no repeater carried it.
7. **CoreScope.** `/api/packets?timeRange=15m&type=<payload type>&limit=200`
   returns recent packets with `hash`, `observation_count`, `observer_name`
   and `resolved_path`; `/api/packets/{id}` lists every observer that heard
   it. The `search=` parameter does not match hashes, so lookup is a time
   window filtered by hash on our side. Channel packets are encrypted, so
   CoreScope cannot attribute them to WX-AUS; the hash is the only key.
   (Found later: the server ignores `timeRange`. The lookup relied on the
   newest-first order instead and asked for 300 packets, about 450 kB a
   time. Since 2026-10-01 it asks by hash, below.)
8. **What the node reports.** The stock companion firmware pushes a heard
   packet to the app only when it fits its serial frame (176 bytes since
   firmware v1.16.0, 172 before it) with three
   bytes to spare (`examples/companion_radio/MyMesh.cpp`, `len + 3 <=
   MAX_FRAME_SIZE`). A repeater's copy of a GRP_DATA datagram is header,
   path byte, one 2-byte hash and the payload; the payload is 3 bytes plus
   the data padded to 16-byte blocks. Up to 157 data bytes that is 167
   bytes and is reported; 158 to 165 is 183 and never is. On 2026-10-01
   all 60 datagrams of 161-165 bytes went unheard and most were resent for
   nothing, so the bot now sends at most 157 (`docs/MeshWX_v5_Spec.md`).
   A channel text message has the same limit at 160 bytes of plaintext:
   timestamp, flags, "WX-AUS: " and 147 bytes of text.

## The system

### DeliveryTracker (`meshcore/delivery.py`)

One object for the life of the process, shared by every radio connection.
The radio hands it every `RX_LOG_DATA` frame (always, not only when MQTT is
on) and every `ACK`.

Every tracked channel send registers an `Outbound` record: kind
(`channel_text` or `channel_data`), the packet hash, a resend function
that repeats the send exactly, sent time, attempt number, and a reference
to the traffic-log event. DM replies have their own schedule (section "DM
requests and replies"); the tracker only routes their ACKs.

- On `RX_LOG_DATA`: parse header and path, hash payload-type + payload. If
  it matches an outstanding record and `path_len ≥ 1`, mark it **echoed**
  with the echo delay, the path bytes (repeater hashes) and the echo's SNR.
  Separately, any packet from anyone with `path_len ≥ 1` updates
  `last_repeat_heard_at`: proof that some repeater is in range.
- On `ACK`: match the code, mark **acked** with the round-trip time.
- A record's timer fires after the **echo window** (`MCW_ECHO_WINDOW_S`,
  default 8 s). Time the bot's own event loop spent blocked is added
  back, up to one more window: a handler that ran late is no proof that
  nobody repeated us. No echo and no ack means **retransmit**, after
  0.5–2 s of jitter, up to `MCW_RETRANSMIT_MAX` times (default 1), unless:
  transmit is off; the per-hour retransmit budget is spent; no repeat from
  anyone was heard in the last 10 minutes once the bot has been up that
  long (nothing would change, and the user's own "no repeater in range"
  case); or the CoreScope check (below) says a repeated copy was observed.
  A packet too long for the node to report an echo of (`echo_visible`) is
  not resent blind: only CoreScope can say it was lost. With
  `MCW_RETRANSMIT_MAX=0` it only measures.
- Every transmission, resends included, waits its turn at the radio
  (`MeshcoreRadio.on_air`): one at a time, 2 s after the last, whether it
  is a packet of an answer, a resend, a text reply, a DM or an advert. A
  resend that hears its echo while it waits stays home. One the radio
  could not send (refused, or the USB link gone) is not counted as a
  resend and costs no budget; the outcome says "radio unavailable".
- The hash stays registered for 60 s after the outcome is written. An echo
  in that time marks the outcome echoed and `late`, on the record too.
- The outcome lands on the traffic-log event as `delivery: {result, echo,
  echo_ms, via, snr, acked, rtt_ms, attempts, resent, skipped, late,
  carried, observed_by, ...}` so the feed, the counters and the public page
  can show it. `echo_ms` and `rtt_ms` are timed from the transmission that
  was heard (the radio reports when a resend actually went on air), not
  from the first send. An event that carries several packets (an answer
  of several) keeps each packet's outcome and shows `{result: "batch",
  packets, heard, pending, resent, parts}`. The last 24 hours of outcomes
  survive a restart (`data/delivery_outcomes.json`); a row's 7th field
  holds `late` and `carried` ("scope": no echo, but CoreScope saw a
  repeat), and the health verdict counts a carried packet as heard.

### Per kind

- **Channel text** (every reply in `reply_mode=channel`, which the Pi runs
  on 2026-09-15, and otherwise the one channel reply a stranger gets):
  compute the hash before sending, register, send with an explicit
  timestamp, resend with the same timestamp. Echoes on the Austin mesh
  normally come back within about 4 s.
- **DM**: see "DM requests and replies" below. DMs are matched on the ACK
  only: the bot does not compute a DM's hash, so it cannot tell "echoed
  but not acked" from "not even echoed".
- **Channel datagrams** (`GRP_DATA`: every v5 broadcast, every answer to an
  app request, and the portal's link test): the same echo logic, always on,
  with no separate switch. The scheduler stamps the v5 `seq` into the packet
  before it goes to the radio, so a resend repeats the stamped bytes under
  the same `seq`. The `seq` counter is saved in `data/warning_state.json`
  and continues after a restart. A resend waits only for the radio's send
  lock, so it can go out after later packets of the same batch.
- **Adverts** are not tracked.

### DM requests and replies (`DmRequests`, `DmOutbox`)

Stock firmware (v1.15 to v1.17.1) and stock apps, nothing added on the
phone. The bot's node ACKs every copy of a DM it receives, 200 ms after
arrival, and the bot cannot know whether that ACK arrived. The sender's app
alone decides to send again, with the same text and the same timestamp or
a new one (PocketMesh keeps it, meshcore_py and meshcore-cli change it).
For its own DMs the bot picks timestamp and attempt. The attempt goes into
the payload and the expected ACK code, and the node keeps the last 8 codes,
so an earlier attempt's ACK still arrives. v1.15 relays drop an ACK code
they already relayed, and attempt 4 repeats attempt 0's code, so attempts
stop at 3. Phones hide copies on contact, timestamp and text.

Field, 15 Sep, one PocketMesh user on a lossy 2-hop link: 13 replies, 3
confirmed on the first try, 3 after the resend, 7 never. 7 of 21 DMs were
copies, 4.7 to 51 s after the first. Replies left within about 1 s of the
node's own ACK, and one of the pair was often lost. A copy of `more` got
"That was the whole reply" while page 2 was still undelivered.

- **Tries.** One timestamp per reply message for all its tries, and no two
  reply messages, to anyone, share one: the ACK code hashes timestamp,
  attempt, text and the bot's own key, not the recipient. With a
  stored route: attempts 0 and 1 on the route, then `reset_path` and
  attempt 2 by flood. With no route: attempts 0 and 1 by flood. Each try
  waits `suggested_timeout × 1.2`, kept between 3 and 30 s, and the next
  try follows 0.5 to 2 s later. The route is reset only before the flood
  try, never after the last one. `MCW_RETRANSMIT_MAX=0` sends attempt 0
  only. DM tries do not use the hourly retransmit budget or the quiet-mesh
  check.
- **Late ACK.** Every attempt's code stays registered. An ACK for any
  attempt confirms the reply, up to 60 s after the last try; one that comes
  after the last wait is recorded as a late confirmation. An ACK handled
  before its try's code is on record (after a stalled event loop) is kept
  30 s and still counts.
- **One reply in flight per contact.** Replies to one contact go out in
  order. The next starts when the one before is confirmed or has failed.
  Contacts never wait on each other. Channel requests answered by DM and
  admin DMs join the same queue. At most 5 replies wait per contact.
- **Pause.** A reply's first try leaves no earlier than
  `MCW_DM_REPLY_DELAY_S` (2 s) after its request arrived, so the node's own
  ACK of the request clears the first repeater first. Admin replies wait
  the same pause.
- **Copies.** A DM is a copy of an earlier request from the same sender
  when key prefix, sender timestamp and text (trimmed, spaces collapsed,
  lower case) match within `MCW_DM_COPY_RETAIN_S` (1800 s), or key prefix
  and text match within `MCW_DM_COPY_WINDOW_S` (120 s) of the request's
  first copy. After that the same text is a new request. Copies are
  recognised under a per-sender lock, before the rate limiter. A copy gets:
  - nothing, when the reply is confirmed, queued or being tried;
  - the same reply again, when it failed: attempt 3 by flood on the same
    timestamp, then, if that fails too and another copy comes, a new
    message (new timestamp, attempts from 0). A reply the node refused
    before any try went out starts again from attempt 0, with no route
    reset. A reply is never rebuilt for
    a copy, and paging never moves on;
  - an answer now, when the rate limiter had dropped the request or its
    handling ended in an error.

  A copy never meets the per-sender spacing. One that gets nothing costs
  nothing; one that sends something counts against the hourly budgets,
  which can still refuse it. Each copy is logged with its sender timestamp
  and its gap from the first copy, and recorded as a `dm_copy` traffic
  event (admin feed only).
- **`more`.** People send it again on purpose, so the same text alone does
  not make a copy. A `more` with the timestamp of an earlier one is a copy.
  A `more` with a new timestamp is a copy only while the reply to the
  `more` before it (for the first `more`, to the command that opened the
  session) is queued, being tried or failed; once that reply is confirmed,
  it is a new request. A `more` without a timestamp follows the same-text
  rule. It sends the first page the sender has not confirmed, chosen when
  the reply is about to go out, not when `more` arrived. It may repeat a
  page whose ACK was lost; it never skips one. A page sent on the channel
  counts as delivered. "That was the whole reply" comes only after the last
  page is confirmed.
- **`>` requests, by datagram or by DM.** Their answer is channel datagrams,
  which carry no ACK. A copy is answered again only when the last answer
  finished going out at least 7 s before for a datagram (the weather tools
  send it again once, after 10 s of silence) and 12 s for a DM (chat apps
  resend automatically 5 to 6 s apart; the iOS weather tool asks again by DM
  after 15 s). The new answer drops the last one's pending echo resends. The app
  request limits still apply. Since spec revision 6 the request itself
  normally arrives as a datagram too (spec 7B): it carries the sender's own
  key prefix and timestamp, so it lands on the same copy record a DM from
  that phone would, and the app's one resend is recognised as a copy
  whichever road each of the two took. One exception: a datagram whose flags
  bit 0 (reads Packed text) is clear is not a copy of one that had it set. It
  is a new request, so an app that could not read a Packed text gets the Text
  at once.
- **156 bytes.** Every DM reply, page marker included, fits in 156 UTF-8
  bytes (the limit is 160; v1.15 phones receive at most 156). Pages are cut
  on bytes as well as characters, never inside a character. Channel
  replies keep their channel budget.
- **Record.** A DM reply's row in `data/delivery_outcomes.json` carries a
  seventh field: `reply` (answer, page, note or admin), `ack_attempt`,
  `late`, `confirm_ms` (first try to confirmation), `route` (hops at the
  first try, or `flood`), `tries`, `messages` (timestamps used), `copies`
  (DMs received for the request, the first included) and `copy_after_try`.
  No text and no key. The row is updated when the reply goes again, is
  confirmed late or gets another copy. The file is written at most once a
  minute, and at shutdown.

### CoreScope correlation (optional, internet)

Off unless `MCW_SCOPE_URL` is set (e.g. `https://scope.digitaino.com`).
Every lookup is fail-soft with a 3 s timeout and never in the send path. It
is one request by hash, `/api/packets?hash=<h>&expand=observations`, a few
kB. Observations stamped more than 2 minutes before the send are dropped:
a packet with fixed content repeats its hash each time the 1-byte `seq`
comes round, and the older sightings are of the earlier packet.

- `MCW_SCOPE_MODE=decide`: when the echo window passes with no local echo,
  one query. Only observers whose copy carries a repeater in its path
  count (`repeated_by`); an observer next door that heard us at zero hops
  proves nothing. At least `MCW_SCOPE_MIN_OBSERVERS` (default 1) of them
  are needed before the retransmit is skipped. (It was 2 until 2026-10-01,
  when 8 resends went out for packets one observer had already seen
  repeated.) Catches the case where our
  node did not hear the repeat but the mesh did. This probe runs seconds
  after the send, while observers are still reporting, so it only ever
  vetoes a resend and never goes on the record.
- `MCW_SCOPE_MODE=stats` (the default): no probe.
- In both modes, 45 s after a send has settled, one query records how many
  observers heard it, how many heard a repeated copy, and through which
  repeaters. A thinner answer never replaces a fuller one.

This is optional, and weather data never depends on it.

### What the operator sees

- Traffic feed, per reply: `echo 1.2 s via D0,3A`, `ack 2.4 s`,
  `resent ×1`, `no echo`, `no ack`, `no echo · not resent: <reason>`, and,
  once CoreScope has answered, the number of observers whose copy came
  through a repeater (paths in the tooltip). A late echo says "(late)". An
  answer of several packets shows `heard 7 of 8`, with each packet's result
  in the tooltip. A copy of a DM request shows as its own line with what it
  got and why.
- Radio › Health tiles: "Heard" (share of tracked sends echoed or acked in
  the last hour, with sent and resent), "Echo" (median echo delay, and the
  24 h share), "Last heard", "Unheard streak", "Loop lag", "Link drops"
  (how often the node fell off the serial link in 24 h, and the last
  reason; on 2026-10-01 the radio and the dish's SDR dropped off USB
  together four times in five minutes, each within seconds of a send,
  which points at USB power). The Overview says how many replies were
  heard back, and how many more CoreScope saw repeated.
- Settings: Text Bot has "Resend if not heard, max" (0 measure only, 1, 2),
  "Echo window (s)", the per-hour budget and the wait before answering a
  request; System › Settings has the CoreScope URL, mode and
  minimum observers.

### The wait before an answer

A request is still being passed on by the repeaters when it reaches the bot,
whether it came through one of them or straight from the phone. On
2026-10-01, 12 of 35 answers sent within a third of a second of such a request lost their first copy, and none of the 8 sent
later did; all 13 resends of small packets that day were for this. Of
the single-packet answers to requests heard direct, 8 of 15 sent within 0.7 s
were echoed first time, against 17 of 19 of all others. So an answer on the
channel waits
`MCW_RELAYED_REPLY_DELAY_S` (1 s) plus up to half as much again at random
(`main.reply_not_before`), however the request came.

### Configuration

```
MCW_RETRANSMIT_MAX=1            # 0 turns the whole thing into measurement only (a DM: attempt 0 only)
MCW_ECHO_WINDOW_S=8
MCW_RETRANSMIT_PER_HOUR=30
MCW_MESH_QUIET_S=600            # no repeat heard from anyone this long: no resend
MCW_SCOPE_URL=                  # e.g. https://scope.digitaino.com
MCW_SCOPE_MODE=stats            # stats | decide
MCW_SCOPE_MIN_OBSERVERS=1       # observers of a REPEATED copy before decide mode skips a resend
MCW_RELAYED_REPLY_DELAY_S=1.0   # an answer on the channel waits this after its request (+ up to half)
MCW_DM_REPLY_DELAY_S=2.0        # a DM reply's first try, at least this long after its request
MCW_DM_COPY_WINDOW_S=120        # same sender and text within this of the first copy: a copy
MCW_DM_COPY_RETAIN_S=1800       # same sender, timestamp and text within this: a copy
```

The Pi's `.env` sets none of `MCW_RETRANSMIT_*`, `MCW_ECHO_*` or `MCW_DM_*`,
so it runs these defaults.

## Verify before trusting it

The plan as written before the first run. The measurement has since moved
the echo window from 5 s to 8 s (`docs/Radio_Swap.md`).

1. Measurement only first (`MCW_RETRANSMIT_MAX=0`) for a day on the Pi:
   confirm echoes match, and read the echo-delay distribution to set the
   window from data rather than a guess.
2. Confirm on two phones that an identical retransmit shows once on a phone
   that got the first copy and shows up on one that missed it.
3. Confirm a DM retry does not show twice on the recipient's phone (the
   attempt counter is inside the plaintext, so the hash differs; the
   companion app is expected to dedupe on sender and timestamp).
4. Check the CoreScope window query finds our hashes within the 15-minute
   range and how long after transmission they appear.

## Effort

`delivery.py` (~250 lines), hooks in `radio.py` send paths and event
subscriptions, three new fields on traffic events, feed and tile changes in
the portal, config keys, tests with recorded RX-log frames. About half a
day, plus the measurement day.
