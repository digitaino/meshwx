// Port of MC1Services/Services/Weather/WeatherNumberingLog.swift (docs/PORTING.md).

import { MeshWXWire } from '../meshwx/index.js'
import { dateFromUnixMinutes } from './WeatherBotState.js'
import { WeatherStateReducer } from './WeatherStateReducer.js'

/**
 * What the debug log says about a bot's numbering: one line for each gap, restart and
 * out-of-order packet, and one for each list received while a gap is open, saying whether it
 * cleared the gap and why.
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
    const tail = `(type ${message.type})${isBacklog ? ' from backlog' : ''}`
    const lines = []
    let noticedGap = false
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
        default:
          break
      }
    }
    if (message.name !== 'digest') return lines

    const list = `the list built at ${message.now_min} (${message.entries.length} entries): `
    if (after.needsDigest) {
      const reason = keptReason({ message, changes, noticedGap, hasOwnRequest, answersOwnRequest })
      lines.push(`${bot}gap kept by ${list}${reason}`)
    } else if ((before.needsDigest || noticedGap) && changes.some((change) => change.kind === 'digestApplied')) {
      const gapAt = noticedGap ? Math.max(before.gapDetectedAt ?? receivedAt, receivedAt) : before.gapDetectedAt
      lines.push(`${bot}gap cleared by ${list}${clearedReason({ message, gapAt })}`)
    }
    return lines
  }
})

function clearedReason({ message, gapAt }) {
  if (gapAt == null) return 'the gap had no time'
  const speaksBefore = dateFromUnixMinutes(message.now_min) - WeatherStateReducer.digestMargin * 1000
  return gapAt < speaksBefore ? 'built more than 2 minutes after the gap' : "it answers this phone's request"
}

function keptReason({ message, changes, noticedGap, hasOwnRequest, answersOwnRequest }) {
  if (changes.some((change) => change.kind === 'futureTimeRejected')) return 'its time is in the future'
  if (changes.some((change) => change.kind === 'digestIgnoredOlder')) return 'older than the list held'
  if (message.entries.length >= MeshWXWire.digestMayBeCutAt) return 'it may have been cut'
  if (hasOwnRequest && (!answersOwnRequest || noticedGap)) return "something was missed after this phone's request"
  if (hasOwnRequest) return 'it leaves out a warning heard just before it'
  return 'not built more than 2 minutes after the gap'
}
