// Port of MC1Services/Services/Weather/WeatherNumbering.swift (docs/PORTING.md).

/**
 * Which of a bot's packet numbers are missing, and what its alert count says about them
 * (spec §17.2, §17.8).
 *
 * A **place** is a packet's position in the bot's run: an integer that only grows, whose low byte
 * is the packet's `seq`. A **carrier** is a list or an Observations that states the alert count. An
 * **open number** is a missing number nothing has explained. A **doubt** is an open number, an
 * `unknown` entry or a lost alert packet.
 *
 * Only four things end an open number: its own packet arriving, a later piece of its answer
 * (`heardPiece`), an equal count, and a list. Only a list ends `unknown`. Only a list or late
 * packets end `lost`. Whatever these rules cannot account for stays a doubt.
 *
 * A numbering is `{ position, missing, unknown, lost, carriers, alerts, isChainBroken, answer,
 * listPosition }`:
 *
 * - `position`: the place of the bot state's `lastSeq`; `position & 0xff` equals it always.
 * - `missing`: `[{ position, noticedAt, isSettled }]`, ascending, at most `numberWindow` back. A
 *   settled number is kept so that its packet, arriving late, is recognised and raises nothing.
 * - `unknown`: `{ before, noticedAt }` or null: anything at a place below `before`.
 * - `lost`: `{ before, noticedAt }` or null: an alert packet at a place below `before`, from
 *   comparisons no longer kept.
 * - `carriers`: `[{ position, count, time, receivedAt, follows }]`, ascending. `time` is the earlier
 *   of the message's own time and its arrival. `follows` false: it cannot be compared with the one
 *   before it.
 * - `alerts`: the places of the Warnings and Cancels received after the first carrier, ascending.
 * - `isChainBroken`: the next carrier cannot be compared with the last one.
 * - `answer`: `{ start, heard }` or null: the multi-packet answer heard last.
 * - `listPosition`: the place of the list held in `digest`; null when not known.
 *
 * Every function here takes a numbering and returns a new one. What the counts say (`verdict`) is
 * derived each time and never stored, so a late alert packet changes it by itself.
 */
export const WeatherNumbering = Object.freeze({
  /** How far back a missing number is tracked by itself, in places. */
  numberWindow: 128,
  alertLimit: 256,
  /** Two counts this far apart are not compared: 256 alerts could lie between them. Seconds. */
  countWindow: 6 * 60 * 60,
  /**
   * How long after the bot was last heard live a packet may still be taken for a missing one. A
   * bot leaves 2 seconds between packets, so in this time it uses at most 60 numbers, and a number
   * comes round to "behind" after 224. Seconds.
   */
  lateFillWindow: 2 * 60,
  /** How long a new loss may still be a packet that is only late. Seconds. */
  cautionDelay: 30,
  /** Pieces of one answer remembered; no answer has as many. */
  heardLimit: 16,

  make({ position = null } = {}) {
    return {
      position,
      missing: [],
      unknown: null,
      lost: null,
      carriers: [],
      alerts: [],
      isChainBroken: false,
      answer: null,
      listPosition: null
    }
  },

  /**
   * A numbering read back from persisted JSON, or null when it cannot be read or does not belong
   * to `lastSeq`: the caller then reads the state as one saved without it.
   */
  decode(json, { lastSeq }) {
    if (json == null || typeof json !== 'object') return null
    const { position = null, unknown = null, lost = null, answer = null, listPosition = null } = json
    const isReadable = isPlaceOrNull(position)
      && isPlaceOrNull(listPosition)
      && isListOf(json.missing, (one) => Number.isInteger(one?.position) && Number.isFinite(one.noticedAt)
        && typeof one.isSettled === 'boolean')
      && isListOf(json.carriers, (one) => Number.isInteger(one?.position) && Number.isInteger(one.count)
        && Number.isFinite(one.time) && Number.isFinite(one.receivedAt) && typeof one.follows === 'boolean')
      && isListOf(json.alerts, Number.isInteger)
      && typeof json.isChainBroken === 'boolean'
      && isEntryOrNull(unknown)
      && isEntryOrNull(lost)
      && (answer == null || (Number.isInteger(answer.start) && isListOf(answer.heard, Number.isInteger)))
    if (!isReadable) return null
    if ((position == null) !== (lastSeq == null)) return null
    if (position != null && (position & 0xff) !== lastSeq) return null
    return {
      position,
      missing: json.missing,
      unknown,
      lost,
      carriers: json.carriers,
      alerts: json.alerts,
      isChainBroken: json.isChainBroken,
      answer,
      listPosition
    }
  },

  // MARK: - Read from it

  /**
   * What two consecutive carriers say about the numbers between them:
   * `{ kind, expected, held }`, `kind` one of `none` (not compared), `equal`, `fewer`, `more`.
   */
  verdict(first, second, { alerts }) {
    const expected = (second.count - first.count) & 0xff
    const held = alerts.filter((place) => place > first.position && place < second.position).length
    const apart = second.receivedAt - first.time
    let kind = 'more'
    if (!second.follows || apart < 0 || apart >= WeatherNumbering.countWindow * 1000) kind = 'none'
    else if (held === expected) kind = 'equal'
    else if (held < expected) kind = 'fewer'
    return { kind, expected, held }
  },

  /** Every two consecutive carriers and their verdict: `[{ first, second, kind, expected, held }]`. */
  pairs(numbering) {
    return numbering.carriers.slice(1).map((second, index) => {
      const first = numbering.carriers[index]
      return { first, second, ...WeatherNumbering.verdict(first, second, numbering) }
    })
  },

  openNumbers(numbering) {
    const equal = WeatherNumbering.pairs(numbering).filter(({ kind }) => kind === 'equal')
    return numbering.missing.filter((one) => !one.isSettled && !equal.some((pair) => isBetween(one.position, pair)))
  },

  /** `[{ before, noticedAt }]`: each says an alert packet at a place below `before` was lost. */
  lostFacts(numbering) {
    const facts = WeatherNumbering.pairs(numbering)
      .filter(({ kind }) => kind === 'fewer')
      .map(({ second }) => ({ before: second.position, noticedAt: second.receivedAt }))
    return numbering.lost == null ? facts : [numbering.lost, ...facts]
  },

  hasDoubt(numbering) {
    return numbering.unknown != null
      || WeatherNumbering.openNumbers(numbering).length > 0
      || WeatherNumbering.lostFacts(numbering).length > 0
  },

  /** When the newest doubt with a known time was noticed, or null. */
  newestNoticedAt(numbering) {
    const doubts = [...WeatherNumbering.openNumbers(numbering), ...WeatherNumbering.lostFacts(numbering)]
    if (numbering.unknown != null) doubts.push(numbering.unknown)
    return doubts.reduce((newest, one) => newer(newest, one.noticedAt), null)
  },

  // MARK: - Places

  /** Moves on to `place`; every number between is missing. */
  advanced(numbering, { to: place, receivedAt }) {
    const missing = [...numbering.missing]
    if (numbering.position != null) {
      for (let skipped = numbering.position + 1; skipped < place; skipped += 1) {
        missing.push({ position: skipped, noticedAt: receivedAt, isSettled: false })
      }
    }
    return { ...numbering, position: place, missing }
  },

  /** The missing place a packet `behind` places back fills, or null when it cannot be a late one. */
  latePlace(numbering, { behind, receivedAt, lastLiveHeardAt, isBacklog }) {
    if (isBacklog || lastLiveHeardAt == null) return null
    const since = (receivedAt - lastLiveHeardAt) / 1000
    if (since < 0 || since > WeatherNumbering.lateFillWindow) return null
    const place = numbering.position - behind
    return numbering.missing.some((one) => one.position === place) ? place : null
  },

  filled(numbering, place) {
    return { ...numbering, missing: numbering.missing.filter((one) => one.position !== place) }
  },

  /**
   * After a silence, a restart or a packet with no place: nothing tracked so far can be followed,
   * so it is one unknown below `before`.
   */
  lostTrack(numbering, { before, position = numbering.position, receivedAt }) {
    return { ...forgotten(numbering), position, unknown: { before, noticedAt: receivedAt } }
  },

  /** Something of unknown kind was missed before the next packet. `at` may be null. */
  raisingUnknown(numbering, { at }) {
    const before = numbering.position == null ? 0 : numbering.position + 1
    return { ...numbering, unknown: { before, noticedAt: at } }
  },

  // MARK: - Alert packets and pieces of an answer

  /** A Warning or a Cancel heard live at `place`. */
  heardAlert(numbering, place) {
    if (numbering.carriers.length === 0 || place <= numbering.carriers[0].position) return numbering
    if (numbering.alerts.includes(place)) return numbering
    return { ...numbering, alerts: [...numbering.alerts, place].sort((lhs, rhs) => lhs - rhs) }
  },

  /**
   * Piece `index` of a multi-packet answer arrived at `place`. When every other number of the
   * answer up to it was received, the one missing among them was a piece of it, and is settled.
   *
   * A bot sends nothing else between the first piece and the last, so the number was a piece's
   * when this piece is an original. A piece sent again keeps its answer's `group` under a new
   * number, and that number can be the one its place in the answer calls for; then its original
   * has a number in the same range, received and failing the test below or missing too, so there
   * are two gaps and nothing is settled. A number after `place` is never settled: a piece the
   * bot's radio refused leaves its number to the next packet.
   */
  heardPiece(numbering, place, { index }) {
    const start = place - index
    const answer = numbering.answer?.start === start ? numbering.answer : { start, heard: [] }
    const gaps = []
    for (let one = start; one < place && gaps.length < 2; one += 1) {
      if (!answer.heard.includes(one)) gaps.push(one)
    }
    const heard = [...answer.heard, place]
    let missing = numbering.missing
    if (gaps.length === 1 && missing.some((one) => one.position === gaps[0])) {
      missing = missing.map((one) => (one.position === gaps[0] ? { ...one, isSettled: true } : one))
      heard.push(gaps[0])
    }
    return { ...numbering, missing, answer: { start, heard: heard.slice(-WeatherNumbering.heardLimit) } }
  },

  // MARK: - Carriers

  /**
   * Whether a message drained from the radio's queue is too old to be placed by its number. A
   * queue holds what came after the last packet heard live, so an older one comes from another
   * radio's queue. `ownTime` is the message's own time.
   */
  isStale(numbering, { ownTime, isList, isBacklog, lastLiveHeardAt }) {
    if (!isBacklog) return false
    if (lastLiveHeardAt != null && ownTime <= lastLiveHeardAt + WeatherNumbering.lateFillWindow * 1000) return true
    const last = numbering.carriers.at(-1)
    return isList && last != null && ownTime < last.time
  },

  /** No count can be compared across `place`. */
  brokenAt(numbering, place) {
    const index = numbering.carriers.findIndex((one) => one.position > place)
    if (index < 0) return { ...numbering, isChainBroken: true }
    return { ...numbering, carriers: notFollowing(numbering.carriers, index) }
  },

  /** A count at `place`; `isLate` when the packet is behind the newest. */
  heardCount(numbering, place, { count, time, receivedAt, isLate }) {
    const carrier = { position: place, count, time, receivedAt, follows: !numbering.isChainBroken }
    if (!isLate) return { ...numbering, carriers: [...numbering.carriers, carrier], isChainBroken: false }
    const above = numbering.carriers.findIndex((one) => one.position > place)
    const index = above < 0 ? numbering.carriers.length : above
    if (index === 0) return numbering
    if (above >= 0) carrier.follows = numbering.carriers[above].follows
    return {
      ...numbering,
      carriers: [...numbering.carriers.slice(0, index), carrier, ...numbering.carriers.slice(index)]
    }
  },

  // MARK: - Lists

  /**
   * What a list at place `before` settles. `noticedBefore` (ms) limits it to what was noticed
   * before then; null settles everything below the list.
   */
  settled(numbering, { before, noticedBefore = null }) {
    const isInTime = (date) => noticedBefore == null || date == null || date < noticedBefore
    const isEnded = (entry) => entry != null && entry.before <= before && isInTime(entry.noticedAt)
    const next = {
      ...numbering,
      missing: numbering.missing.map((one) => (
        one.position < before && isInTime(one.noticedAt) ? { ...one, isSettled: true } : one
      )),
      unknown: isEnded(numbering.unknown) ? null : numbering.unknown,
      lost: isEnded(numbering.lost) ? null : numbering.lost
    }
    if (noticedBefore == null) {
      next.carriers = numbering.carriers.filter((one) => one.position >= before)
      next.alerts = numbering.alerts.filter((place) => place >= before)
      return next
    }
    WeatherNumbering.pairs(numbering).forEach(({ kind, second }, index) => {
      if (kind === 'fewer' && second.position <= before && second.receivedAt < noticedBefore) {
        next.carriers = notFollowing(next.carriers, index + 1)
      }
    })
    return next
  },

  // MARK: - Bounds

  /** Keeps the numbering within its limits. What no longer fits becomes `unknown` or `lost`. */
  trimmed(numbering) {
    if (numbering.position == null) return numbering
    const horizon = numbering.position - WeatherNumbering.numberWindow
    let next = numbering
    while (next.carriers.length >= 2 && next.carriers[1].position < horizon) {
      next = folded(next, WeatherNumbering.pairs(next).slice(0, 1))
      next = { ...next, carriers: next.carriers.slice(1) }
    }
    if (next.missing.some((one) => one.position < horizon)) {
      let unknown = next.unknown
      for (const one of WeatherNumbering.openNumbers(next)) {
        if (one.position < horizon) unknown = joined(unknown, { before: one.position + 1, noticedAt: one.noticedAt })
      }
      next = { ...next, unknown, missing: next.missing.filter((one) => one.position >= horizon) }
    }
    const first = next.carriers[0]
    if (next.alerts.some((place) => first == null || place <= first.position)) {
      next = { ...next, alerts: first == null ? [] : next.alerts.filter((place) => place > first.position) }
    }
    if (next.alerts.length > WeatherNumbering.alertLimit) {
      next = { ...forgotten(next), missing: folded(next, WeatherNumbering.pairs(next)).missing }
    }
    return next
  }
})

function isBetween(place, { first, second }) {
  return place > first.position && place < second.position
}

function newer(lhs, rhs) {
  if (lhs == null) return rhs ?? null
  return rhs == null ? lhs : Math.max(lhs, rhs)
}

/** Two entries as one: the larger `before`, the newer known time. */
function joined(held, entry) {
  if (held == null) return entry
  return { before: Math.max(held.before, entry.before), noticedAt: newer(held.noticedAt, entry.noticedAt) }
}

function notFollowing(carriers, index) {
  return carriers.map((one, position) => (position === index ? { ...one, follows: false } : one))
}

/** Writes down what `pairs` say, for carriers that are about to go. */
function folded(numbering, pairs) {
  let { missing, lost } = numbering
  for (const pair of pairs) {
    if (pair.kind === 'equal') {
      missing = missing.map((one) => (isBetween(one.position, pair) ? { ...one, isSettled: true } : one))
    } else if (pair.kind === 'fewer') {
      lost = joined(lost, { before: pair.second.position, noticedAt: pair.second.receivedAt })
    }
  }
  return { ...numbering, missing, lost }
}

function forgotten(numbering) {
  const { lost } = folded(numbering, WeatherNumbering.pairs(numbering))
  return { ...numbering, lost, missing: [], carriers: [], alerts: [], answer: null, isChainBroken: false }
}

function isPlaceOrNull(value) {
  return value == null || Number.isInteger(value)
}

function isEntryOrNull(value) {
  return value == null
    || (Number.isInteger(value.before) && (value.noticedAt == null || Number.isFinite(value.noticedAt)))
}

function isListOf(value, isElement) {
  return Array.isArray(value) && value.every((one) => isElement(one))
}
