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
    const { state: after, changes } = WeatherStateReducer.apply(message, { to: before, receivedAt, answersOwnRequest })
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
      cleared(at + 3, 0, 'built more than 2 minutes after the gap')
    ])
    assert.deepStrictEqual(new Bot({ needsDigest: true }).lines(list(1)), [
      cleared(at, 0, 'the gap had no time')
    ])
    assert.deepStrictEqual(gapped().lines(list(4), F.t0 + 10_000, answer), [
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
})
