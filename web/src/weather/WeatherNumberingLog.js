// Port of MC1Services/Services/Weather/WeatherNumberingLog.swift (docs/PORTING.md).

import { MeshWXWire } from '../meshwx/index.js'
import { dateFromUnixMinutes } from './WeatherBotState.js'
import { WeatherNumbering } from './WeatherNumbering.js'
import { WeatherStateReducer } from './WeatherStateReducer.js'

/**
 * What the debug log says about a bot's numbering: one line for each gap, restart, late and
 * out-of-order packet, for the numbers an answer's piece or a list settles, for each new result of
 * comparing two alert counts, and for each list received while something is in doubt, saying
 * whether it cleared the doubt and why.
 */
export const WeatherNumberingLog = Object.freeze({
  /**
   * The lines for one message, given the state before and after the reducer applied it.
   * `hasOwnRequest`: the message is a list that answers a request of this phone's.
   * `answersOwnRequest`: what the reducer was told.
   */
  lines({ before, after, message, changes, receivedAt, isBacklog, hasOwnRequest, answersOwnRequest }) {
    if (changes.some((change) => change.kind === 'duplicate')) return []
    const bot = `Bot ${message.bot}: `
    const queued = isBacklog ? ' from backlog' : ''
    const tail = `(type ${message.type})${queued}`
    const lines = []
    let noticedGap = false
    let lateSeq = null
    for (const change of changes) {
      switch (change.kind) {
        case 'sequenceGap': {
          const missed = (change.received - change.expected) & 0xff
          lines.push(`${bot}gap, expected ${change.expected}, got ${change.received} ${tail}, ${missed} missed`)
          noticedGap = true
          break
        }
        case 'sequenceRestart':
          lines.push(`${bot}numbering restarted, last was ${change.last}, got ${change.received} ${tail}`)
          noticedGap = true
          break
        case 'outOfOrder':
          lines.push(`${bot}out of order, newest is ${before.lastSeq}, got ${change.seq} ${tail}`)
          noticedGap = true
          break
        case 'lateArrival':
          lines.push(`${bot}late ${change.seq} ${tail}, no longer missing`)
          lateSeq = change.seq
          break
        default:
          break
      }
    }

    const was = before.numbering
    const is = after.numbering
    const wasDoubtful = WeatherNumbering.hasDoubt(was)
    const isApplied = changes.some((change) => change.kind === 'digestApplied')
    const settled = newlySettled(was, is)
    if (settled.length > 0 && message.group != null) {
      lines.push(`${bot}${numbers(settled)} excused, a piece of the answer ${message.group}`)
    }
    const latePlace = lateSeq == null ? null : was.position - ((before.lastSeq - lateSeq) & 0xff)
    for (const line of countLines({ before, after, message, changes, receivedAt, latePlace })) lines.push(bot + line)
    // Only trimming makes an `unknown` this far behind the newest number.
    if (is.unknown != null && is.unknown.before !== was.unknown?.before
      && is.unknown.before <= is.position - WeatherNumbering.numberWindow) {
      lines.push(`${bot}nothing before ${is.unknown.before & 0xff} is tracked any more, only a list can settle it`)
    }
    if (message.name !== 'digest') return lines
    if (settled.length > 0) lines.push(`${bot}${numbers(settled)} settled by the list`)

    const list = `the list built at ${message.now_min} (${message.entries.length} entries): `
    if (WeatherNumbering.hasDoubt(is)) {
      const reason = keptReason({
        after, message, changes, noticedGap, hasOwnRequest, answersOwnRequest, latePlace
      })
      lines.push(`${bot}gap kept by ${list}${reason}`)
    } else if ((wasDoubtful || noticedGap) && isApplied) {
      const heldAt = WeatherNumbering.newestNoticedAt(was)
      const gapAt = noticedGap ? Math.max(heldAt ?? receivedAt, receivedAt) : heldAt
      const isAnswer = answersOwnRequest && !noticedGap
      lines.push(`${bot}gap cleared by ${list}${clearedReason({ message, gapAt, isAnswer })}`)
    }
    return lines
  }
})

function clearedReason({ message, gapAt, isAnswer }) {
  if (gapAt == null) return 'the gap had no time'
  const speaksBefore = dateFromUnixMinutes(message.now_min) - WeatherStateReducer.digestMargin * 1000
  if (gapAt < speaksBefore) return 'built more than 2 minutes after the gap'
  return isAnswer ? "it answers this phone's request" : 'it states the alert count'
}

function keptReason({
  after, message, changes, noticedGap, hasOwnRequest, answersOwnRequest, latePlace
}) {
  const has = (...kinds) => changes.some((change) => kinds.includes(change.kind))
  if (has('futureTimeRejected')) return 'its time is in the future'
  if (has('digestIgnoredOlder')) return 'older than the list held'
  if (message.entries.length >= MeshWXWire.digestMayBeCutAt) return 'it may have been cut'
  const hasCount = message.alerts_sent != null
  if (hasCount && has('sequenceRestart', 'outOfOrder')) return 'its place in the numbering is not known'
  const place = latePlace ?? after.numbering.position
  if (hasCount && WeatherNumbering.openNumbers(after.numbering).some((one) => one.position > place)) {
    return 'something was missed after it'
  }
  if (hasOwnRequest && (!answersOwnRequest || noticedGap)) return "something was missed after this phone's request"
  if (hasOwnRequest || hasCount) return 'it leaves out a warning heard just before it'
  return 'not built more than 2 minutes after the gap'
}

/** The places this message settled, ones it revealed itself included. */
function newlySettled(before, after) {
  const settledBefore = new Set(before.missing.filter((one) => one.isSettled).map((one) => one.position))
  return after.missing
    .filter((one) => one.isSettled && !settledBefore.has(one.position))
    .map((one) => one.position)
}

/** One line for each two consecutive counts whose comparison is new or came out differently. */
function countLines({ before, after, message, changes, receivedAt, latePlace }) {
  const key = ({ first, second }) => `${first.position}:${second.position}`
  const was = before.numbering
  const is = after.numbering
  const known = new Map(WeatherNumbering.pairs(was).map((pair) => [key(pair), pair]))
  const pairs = WeatherNumbering.pairs(is)

  // A list that settled everything before it dropped the count it was compared with. After a long
  // silence or a restart that count was dropped uncompared.
  const isApplied = changes.some((change) => change.kind === 'digestApplied')
  const isRestart = changes.some((change) => change.kind === 'sequenceRestart')
  const isLongSilence = before.lastHeardAt != null
    && (receivedAt - before.lastHeardAt) / 1000 > WeatherStateReducer.duplicateWindowReset
    && message.seq !== ((before.lastSeq + 1) & 0xff)
  if (isApplied && !isRestart && !isLongSilence) {
    const place = latePlace ?? is.position
    const second = is.carriers.find((one) => one.position === place)
    const first = was.carriers.filter((one) => one.position < place).at(-1)
    if (second != null && first != null && !is.carriers.some((one) => one.position < place)) {
      pairs.unshift({ first, second, ...WeatherNumbering.verdict(first, second, was) })
    }
  }

  const openBefore = new Set(WeatherNumbering.openNumbers(was).map((one) => one.position))
  const trackedBefore = new Set(was.missing.map((one) => one.position))
  const revealed = is.missing.map((one) => one.position).filter((place) => !trackedBefore.has(place))
  const inQuestion = [...openBefore, ...revealed]
    .filter((place) => place !== latePlace)
    .sort((lhs, rhs) => lhs - rhs)

  const lines = []
  for (const pair of pairs) {
    const { first, second, kind, expected, held } = pair
    const last = known.get(key(pair))
    if (last != null && last.kind === kind && last.expected === expected && last.held === held) continue
    const from = first.position & 0xff
    const to = second.position & 0xff
    if (kind === 'none') {
      if (last == null) lines.push(`alert counts at ${from} and ${to} cannot be compared`)
      continue
    }
    const between = inQuestion.filter((place) => place > first.position && place < second.position)
    let tail = ', an alert was missed'
    if (kind === 'more') tail = ', not understood'
    if (kind === 'equal') {
      if (between.length > 0) tail = `, none of ${numbers(between)} was an alert`
      else if (last != null && last.kind !== kind) tail = ''
      else continue
    }
    lines.push(`alert count ${from} to ${to}: ${expected} sent, ${held} received${tail}`)
  }
  return lines
}

/** Ascending places as `seq` values, runs of consecutive places joined: `12-15, 18`. */
function numbers(places) {
  const runs = []
  for (const place of places) {
    const run = runs.at(-1)
    if (run != null && place === run.last + 1) run.last = place
    else runs.push({ first: place, last: place })
  }
  return runs
    .map(({ first, last }) => (first === last ? `${first & 0xff}` : `${first & 0xff}-${last & 0xff}`))
    .join(', ')
}
