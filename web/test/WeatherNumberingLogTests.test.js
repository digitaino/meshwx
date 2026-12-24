// Port of MC1ServicesTests/Weather/WeatherNumberingLogTests.swift (docs/PORTING.md).

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { WeatherBotState, WeatherNumberingLog, WeatherStateReducer } from '../src/weather/index.js'
import * as F from './helpers/weather-fixtures.js'

const observations = (seq) => F.observations({ seq, stations: [[202, 88]] })

/** A bot whose lines are read off the reducer's own changes. */
class Bot {
  constructor(fields = {}) {
    this.state = { ...WeatherBotState.make({ botID: F.botID }), ...fields }
  }

  lines(message, receivedAt = F.t0, { isBacklog = false, hasOwnRequest = false, answersOwnRequest = false } = {}) {
    const before = this.state
    const { state: after, changes } = WeatherStateReducer.apply(message, {
      to: before, receivedAt, answersOwnRequest, isBacklog
    })
    this.state = after
    return WeatherNumberingLog.lines({
      before, after, message, changes, receivedAt, isBacklog, hasOwnRequest, answersOwnRequest
    })
  }
}

/** Seq 2 is lost, and noticed at t0. */
function gapped() {
  const bot = new Bot()
  bot.lines(observations(1))
  bot.lines(observations(3))
  return bot
}

const answer = { hasOwnRequest: true, answersOwnRequest: true }
const minutes = (value) => value * 60_000

describe('WeatherNumberingLog', () => {
  it('each kind of break writes its line', () => {
    const bot = new Bot()
    assert.deepStrictEqual(bot.lines(observations(254)), [])
    assert.deepStrictEqual(bot.lines(observations(1)), [
      'Bot 19578: gap, expected 255, got 1 (type 4), 2 missed'
    ])
    assert.deepStrictEqual(bot.lines(observations(0), F.t0, { isBacklog: true }), [
      'Bot 19578: out of order, newest is 1, got 0 (type 4) from backlog'
    ])
    assert.deepStrictEqual(bot.lines(observations(150)), [
      'Bot 19578: numbering restarted, last was 1, got 150 (type 4)'
    ])
    assert.deepStrictEqual(bot.lines(observations(152), F.t0, { isBacklog: true }), [
      'Bot 19578: gap, expected 151, got 152 (type 4) from backlog, 1 missed'
    ])
  })

  it('a list says why it cleared or kept a gap', () => {
    const at = F.t0Minutes
    const list = (seq, nowMinutes = at, entries = []) => F.digest({ seq, nowMinutes, entries })
    const cleared = (built, count, reason) =>
      `Bot 19578: gap cleared by the list built at ${built} (${count} entries): ${reason}`
    const kept = (built, count, reason) =>
      `Bot 19578: gap kept by the list built at ${built} (${count} entries): ${reason}`

    assert.deepStrictEqual(gapped().lines(list(4, at + 3), F.t0 + minutes(3), answer), [
      'Bot 19578: 2 settled by the list',
      cleared(at + 3, 0, 'built more than 2 minutes after the gap')
    ])
    assert.deepStrictEqual(new Bot(WeatherBotState.raiseUnknown(WeatherBotState.make({ botID: F.botID }), { at: null })).lines(list(1)), [
      cleared(at, 0, 'the gap had no time')
    ])
    assert.deepStrictEqual(gapped().lines(list(4), F.t0 + 10_000, answer), [
      'Bot 19578: 2 settled by the list',
      cleared(at, 0, "it answers this phone's request")
    ])

    assert.deepStrictEqual(gapped().lines(list(4, at + 60), F.t0, answer), [
      kept(at + 60, 0, 'its time is in the future')
    ])
    const older = gapped()
    older.lines(list(4))
    assert.deepStrictEqual(older.lines(list(5, at - 1), F.t0, answer), [
      kept(at - 1, 0, 'older than the list held')
    ])
    const entries = Array.from({ length: 24 }, (_, index) => [{ event: 3, office: 35, etn: index }, 60])
    assert.deepStrictEqual(gapped().lines(list(4, at + 3, entries), F.t0 + minutes(3), answer), [
      kept(at + 3, 24, 'it may have been cut')
    ])
    assert.deepStrictEqual(gapped().lines(list(4), F.t0, { hasOwnRequest: true }), [
      kept(at, 0, "something was missed after this phone's request")
    ])
    assert.deepStrictEqual(gapped().lines(list(5), F.t0, answer), [
      'Bot 19578: gap, expected 4, got 5 (type 3), 1 missed',
      kept(at, 0, "something was missed after this phone's request")
    ])
    const doubted = new Bot()
    doubted.lines(F.warning({ seq: 1 }), F.t0 - 30_000)
    doubted.lines(observations(3), F.t0 - 10_000)
    assert.deepStrictEqual(doubted.lines(list(4), F.t0, answer), [
      kept(at, 0, 'it leaves out a warning heard just before it')
    ])
    assert.deepStrictEqual(gapped().lines(list(4)), [
      kept(at, 0, 'not built more than 2 minutes after the gap')
    ])

    // With no gap open a list writes nothing.
    assert.deepStrictEqual(new Bot().lines(list(1)), [])
  })

  it('a copy writes nothing', () => {
    const bot = gapped()
    assert.deepStrictEqual(bot.lines(observations(3)), [])
    const list = F.digest({ seq: 4, entries: [] })
    assert.equal(bot.lines(list).length, 1)
    assert.deepStrictEqual(bot.lines(list), [])
  })

  it('each new line, as text', () => {
    const b = 'Bot 19578: '
    const O = (seq, alertsSent = null) => F.observations({ seq, stations: [[202, 88]], alertsSent })
    const piece = (index, total = 4) => F.text({ seq: 10 + index, group: 10, index, total, text: 'x' })
    const live = (messages, fields = {}) => {
      const bot = new Bot({ lastLiveHeardAt: F.t0, ...fields })
      for (const message of messages) bot.lines(message)
      return bot
    }
    assert.deepStrictEqual(live([O(1), O(3)]).lines(O(2)), [`${b}late 2 (type 4), no longer missing`])
    assert.deepStrictEqual(live([O(9)]).lines(piece(1)), [
      `${b}gap, expected 10, got 11 (type 6), 1 missed`, `${b}10 excused, a piece of the answer 10`
    ])

    // The counts.
    assert.deepStrictEqual(live([O(10, 5)]).lines(O(12, 5)), [
      `${b}gap, expected 11, got 12 (type 4), 1 missed`,
      `${b}alert count 10 to 12: 0 sent, 0 received, none of 11 was an alert`
    ])
    assert.deepStrictEqual(live([O(10, 5), F.warning({ seq: 14 })]).lines(O(16, 6)).at(-1),
      `${b}alert count 10 to 16: 1 sent, 1 received, none of 11-13, 15 was an alert`)
    assert.deepStrictEqual(live([O(10, 5)]).lines(O(11, 5)), [], 'nothing was missing')
    const lossy = live([O(10, 5)])
    assert.deepStrictEqual(lossy.lines(O(12, 6)).at(-1), `${b}alert count 10 to 12: 1 sent, 0 received, an alert was missed`)
    assert.deepStrictEqual(lossy.lines(F.warning({ seq: 11 })), [
      `${b}late 11 (type 1), no longer missing`, `${b}alert count 10 to 12: 1 sent, 1 received`
    ])
    assert.deepStrictEqual(live([O(10, 5), F.warning({ seq: 11 })]).lines(O(12, 5)), [
      `${b}alert count 10 to 12: 0 sent, 1 received, not understood`
    ])
    const broken = live([O(10, 5), O(11)])
    assert.deepStrictEqual(broken.lines(O(12, 5)), [`${b}alert counts at 10 and 12 cannot be compared`])
    assert.deepStrictEqual(broken.lines(F.forecast({ seq: 13 })), [], 'said once')

    const far = live([O(10), O(12)])
    far.lines(F.forecast({ seq: 139 }))
    assert.deepStrictEqual(far.lines(F.forecast({ seq: 140 })), [
      `${b}nothing before 12 is tracked any more, only a list can settle it`
    ])

    // Lists.
    const at = F.t0Minutes
    const list = (seq, alertsSent = 5, entries = []) => F.digest({ seq, alertsSent, entries })
    const tail = (count = 0) => `the list built at ${at} (${count} entries): `
    assert.deepStrictEqual(live([O(10, 5), O(12)]).lines(list(14)), [
      `${b}gap, expected 13, got 14 (type 3), 1 missed`,
      `${b}alert counts at 10 and 14 cannot be compared`,
      `${b}11, 13 settled by the list`,
      `${b}gap cleared by ${tail()}it states the alert count`
    ])
    const kept = (bot, message, options) => bot.lines(message, F.t0, options).at(-1)
    const because = (reason, count = 0) => `${b}gap kept by ${tail(count)}${reason}`
    assert.equal(kept(live([O(100)]), list(50)), because('its place in the numbering is not known'))
    assert.equal(kept(live([O(100)]), list(98)), because('its place in the numbering is not known'))
    assert.equal(kept(live([O(1), O(5)]), list(3)), because('something was missed after it'))
    assert.equal(kept(live([O(1), O(3), F.warning({ seq: 4 })]), list(5)),
      because('it leaves out a warning heard just before it'))
    assert.equal(kept(live([O(1), O(3)]), list(4, null), { isBacklog: true }),
      because('not built more than 2 minutes after the gap'))
  })
})
