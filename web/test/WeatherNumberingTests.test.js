// Port of MC1ServicesTests/Weather/WeatherNumberingTests.swift (docs/PORTING.md).
//
// Which of a bot's numbers are missing, and what its alert count says about them (spec §17.2,
// §17.8). "O 10/5" in a comment is Observations with seq 10 and count 5.

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { WeatherBotState, WeatherNumbering, WeatherStateReducer } from '../src/weather/index.js'
import * as F from './helpers/weather-fixtures.js'

const seconds = (value) => value * 1000
const minutes = (value) => value * 60_000
const hours = (value) => value * 3_600_000

/** A bot heard as `WeatherService` hears one: every live message moves `lastLiveHeardAt`. */
class Bot {
  constructor() {
    this.state = WeatherBotState.make({ botID: F.botID })
  }

  get numbering() { return this.state.numbering }

  hear(message, at = F.t0, { isBacklog = false, ...options } = {}) {
    const { state, changes } = WeatherStateReducer.apply(message, {
      to: this.state, receivedAt: at, isBacklog, ...options
    })
    this.state = state
    const isCopy = changes.some(({ kind }) => kind === 'duplicate')
    if (!isBacklog && !isCopy) this.state = { ...state, lastLiveHeardAt: Math.max(state.lastLiveHeardAt ?? at, at) }
    return changes.map(({ kind }) => kind)
  }

  /** Observations, with a time of its own that is its arrival cut to the minute. */
  O(seq, count = null, at = F.t0, options = {}) {
    return this.hear(F.observations({
      seq: seq & 0xff, timestampMinutes: Math.floor(at / 60_000), stations: [[202, 88]], alertsSent: count
    }), at, options)
  }

  W(seq, at = F.t0, options = {}) {
    return this.hear(F.warning({ seq: seq & 0xff }), at, options)
  }

  L(seq, count = null, at = F.t0, { entries = [], builtMinutes = Math.floor(at / 60_000), ...options } = {}) {
    return this.hear(F.digest({ seq: seq & 0xff, nowMinutes: builtMinutes, entries, alertsSent: count }), at, options)
  }

  get hasDoubt() { return WeatherNumbering.hasDoubt(this.numbering) }
  get open() { return WeatherNumbering.openNumbers(this.numbering).map((one) => one.position) }
  get verdicts() { return WeatherNumbering.pairs(this.numbering).map(({ kind }) => kind) }
  get lost() { return WeatherNumbering.lostFacts(this.numbering) }
}

const make = (build) => {
  const bot = new Bot()
  build(bot)
  return bot
}

describe('WeatherNumbering: missing numbers', () => {
  it('a gap records each skipped number, and one arriving late is crossed off', () => {
    const bot = make((one) => { one.O(1); one.O(4) })
    assert.deepStrictEqual(bot.numbering.missing, [
      { position: 2, noticedAt: F.t0, isSettled: false }, { position: 3, noticedAt: F.t0, isSettled: false }
    ])
    assert.deepStrictEqual(bot.W(3, F.t0 + seconds(9)), ['lateArrival', 'warningStored'])
    assert.deepStrictEqual(bot.open, [2])
    assert.equal(bot.hasDoubt, true)
    assert.equal(bot.O(2, null, F.t0 + seconds(10))[0], 'lateArrival')
    assert.equal(bot.hasDoubt, false)
    assert.equal(bot.state.needsDigest, false)
    assert.equal(bot.state.gapDetectedAt, null)
    assert.equal(bot.numbering.position, 4)
  })

  it('a late packet is believed only live and within two minutes', () => {
    const late = (at, { isBacklog = false, neverLive = false } = {}) => {
      const bot = make((one) => { one.O(1); one.O(3) })
      if (neverLive) bot.state = { ...bot.state, lastLiveHeardAt: null }
      bot.O(2, null, at, { isBacklog })
      return bot
    }
    for (const after of [0, 119, 120]) assert.equal(late(F.t0 + seconds(after)).hasDoubt, false, `${after} s`)
    for (const bot of [
      late(F.t0 + seconds(121)), late(F.t0 - seconds(1)), late(F.t0 + seconds(5), { isBacklog: true }),
      late(F.t0 + seconds(5), { neverLive: true })
    ]) {
      assert.deepStrictEqual(bot.open, [])
      assert.equal(bot.numbering.unknown.before, 4)
    }
  })

  it('a late packet that fits no hole is a doubt only a list settles', () => {
    const bot = make((one) => { one.O(10); one.O(12) })
    assert.equal(bot.O(8, null, F.t0 + seconds(5))[0], 'outOfOrder')
    assert.deepStrictEqual(bot.numbering.unknown, { before: 13, noticedAt: F.t0 + seconds(5) })
    bot.O(11, null, F.t0 + seconds(6))
    bot.O(13, 5, F.t0 + minutes(1))
    bot.O(14, 5, F.t0 + minutes(2))
    assert.equal(bot.hasDoubt, true)
    bot.L(15, null, F.t0 + minutes(10))
    assert.equal(bot.hasDoubt, false)

    const heard = make((one) => { for (let seq = 1; seq <= 33; seq += 1) one.O(seq) })
    assert.deepStrictEqual(heard.O(1), ['duplicate'])
    assert.equal(heard.hasDoubt, false)
  })

  it('a restart and a long silence leave one unknown', () => {
    const restarted = make((one) => { one.O(100); one.O(103); one.O(50, null, F.t0 + minutes(1)) })
    // 206 places on: the first number after 103 whose low byte is 50 is 306.
    assert.equal(restarted.numbering.position, 306)
    assert.deepStrictEqual(restarted.numbering.missing, [])
    assert.deepStrictEqual(restarted.numbering.unknown, { before: 306, noticedAt: F.t0 + minutes(1) })

    const later = F.t0 + hours(7)
    const silent = make((one) => { one.O(100); one.O(103); one.O(110, null, later) })
    assert.deepStrictEqual(silent.numbering.missing, [])
    assert.deepStrictEqual(silent.numbering.unknown, { before: 110, noticedAt: later })
    const same = make((one) => { one.O(100); one.hear(F.forecast({ seq: 100 }), later) })
    assert.equal(same.numbering.position, 356)
    const next = make((one) => { one.O(100); one.O(101, null, later) })
    assert.equal(next.hasDoubt, false)
  })

  it('numbers more than 128 back become one unknown, never nothing', () => {
    const bot = make((one) => { one.O(10); one.O(12); one.O(139) })
    // 13 to 138 are missing too, which is beside the point: 11 is 128 back.
    assert.equal(bot.open[0], 11)
    assert.equal(bot.numbering.unknown, null)
    bot.O(140)
    assert.equal(bot.open[0], 13)
    assert.deepStrictEqual(bot.numbering.unknown, { before: 12, noticedAt: F.t0 })
    bot.O(141, 5)
    bot.O(142, 5)
    assert.deepStrictEqual(bot.verdicts, ['equal'])
    assert.deepStrictEqual(bot.numbering.unknown, { before: 14, noticedAt: F.t0 })
  })

  it('the bounds hold', () => {
    const bot = new Bot()
    for (let seq = 0; seq < 1000; seq += 1) {
      if (seq % 3 === 1) continue
      const at = F.t0 + seconds(2 * seq)
      if (seq % 3 === 0) bot.O(seq, seq & 0xff, at)
      else bot.W(seq, at)
      const { missing, alerts, carriers, position } = bot.numbering
      assert.ok(missing.length <= 128 && alerts.length <= 256 && carriers.length <= 130)
      assert.ok(missing.every((one) => one.position >= position - 128))
      assert.equal(position & 0xff, bot.state.lastSeq)
    }
    assert.equal(bot.hasDoubt, true)
    assert.notEqual(bot.numbering.lost, null)

    // One count and then alerts without end.
    const alerts = make((one) => { one.O(0, 0) })
    for (let seq = 1; seq < 600; seq += 1) {
      alerts.W(seq, F.t0 + seconds(2 * seq))
      assert.ok(alerts.numbering.alerts.length <= 256)
    }
    const answer = new Bot()
    for (let index = 0; index < 40; index += 1) {
      answer.hear(F.text({ seq: index, group: 0, index, total: 40, text: 'x' }))
      assert.ok(answer.numbering.answer.heard.length <= 16)
    }
  })
})

describe('WeatherNumbering: pieces of an answer', () => {
  const kinds = {
    text: (chunk) => F.text({ ...chunk, text: 'x' }),
    'packed text': (chunk) => F.packedText({ ...chunk, text: 'x' }),
    'unreadable packed text': (chunk) => F.packedText({ ...chunk, table: 9, text: null }),
    'area sweep': (chunk) => F.areaSweep({ ...chunk, entries: [] })
  }

  it('a later piece excuses the one number missing before it', () => {
    for (const [name, piece] of Object.entries(kinds)) {
      for (const group of [10, 254]) {
        const after = (indexes, total = 5) => make((one) => {
          one.O(group - 1)
          for (const index of indexes) one.hear(piece({ seq: (group + index) & 0xff, group, index, total }))
        })
        const label = `${name}, group ${group}`
        assert.equal(after([1]).hasDoubt, false, `${label}: piece 0 lost`)
        assert.equal(after([0, 2]).hasDoubt, false, `${label}: piece 1 lost`)
        assert.equal(after([0, 2, 4]).hasDoubt, false, `${label}: 1 and then 3 lost`)
        assert.deepStrictEqual(after([0, 3]).open, [group + 1, group + 2], `${label}: two in a row`)
      }
    }
  })

  it('a lost last piece is not excused', () => {
    const bot = make((one) => {
      one.O(9)
      for (const index of [0, 1]) one.hear(F.text({ seq: 10 + index, group: 10, index, total: 3, text: 'x' }))
      one.O(13)
    })
    assert.deepStrictEqual(bot.open, [12])
  })

  it('a refused piece excuses nothing', () => {
    const bot = make((one) => {
      one.O(9)
      one.hear(F.text({ seq: 11, group: 10, index: 2, total: 3, text: 'x' }))
    })
    assert.deepStrictEqual(bot.open, [10])
  })

  it('a resent piece does not excuse an alert sent before it', () => {
    const piece = (seq, index) => F.text({ seq, group: 10, index, total: 4, text: 'x' })
    // Pieces 1 and 2 were refused by the bot's radio; piece 3 went out as 11, a Warning as 12.
    const neither = make((one) => { one.O(9); one.hear(piece(10, 0)); one.hear(piece(13, 3)) })
    assert.deepStrictEqual(neither.open, [11, 12])
    const original = make((one) => {
      one.O(9)
      one.hear(piece(10, 0))
      one.hear(piece(11, 3))
      one.hear(piece(13, 3))
    })
    assert.deepStrictEqual(original.open, [12])
  })

  it('an alert just before an answer is not excused', () => {
    const bot = make((one) => {
      one.O(8)
      one.hear(F.text({ seq: 10, group: 10, index: 0, total: 2, text: 'x' }))
      one.hear(F.text({ seq: 11, group: 10, index: 1, total: 2, text: 'x' }))
    })
    assert.deepStrictEqual(bot.open, [9])
  })

  it('a number already settled arrives late without raising anything', () => {
    const piece = (index) => F.text({ seq: 10 + index, group: 10, index, total: 3, text: 'x' })
    const bot = make((one) => { one.O(9); one.hear(piece(0)); one.hear(piece(2)) })
    assert.equal(bot.numbering.missing.length, 1)
    assert.equal(bot.hear(piece(1), F.t0 + seconds(9))[0], 'lateArrival')
    assert.equal(bot.hasDoubt, false)
    assert.deepStrictEqual(bot.numbering.missing, [])
  })
})

describe('WeatherNumbering: the alert count', () => {
  it('an equal count settles the numbers between two carriers', () => {
    const bot = make((one) => { one.O(10, 5); one.O(13, 5) })
    assert.deepStrictEqual(bot.verdicts, ['equal'])
    assert.equal(bot.hasDoubt, false)
    bot.hear(F.forecast({ seq: 15 }))
    assert.deepStrictEqual(bot.open, [14])
  })

  it('a higher count says an alert was lost', () => {
    const bot = make((one) => { one.O(10, 5); one.O(13, 6, F.t0 + seconds(5)) })
    assert.deepStrictEqual(bot.lost, [{ before: 13, noticedAt: F.t0 + seconds(5) }])
    assert.deepStrictEqual(bot.open, [11, 12])
    // The bot's radio sent a packet without confirming it, so the next one has its number.
    const noGap = make((one) => { one.O(10, 5); one.O(11, 6) })
    assert.deepStrictEqual(noGap.open, [])
    assert.equal(noGap.lost.length, 1)
    assert.equal(noGap.hasDoubt, true)
  })

  it('a repeated alert does not hide a lost one', () => {
    const bot = make((one) => { one.O(10, 5); one.W(11); one.W(13); one.O(14, 8) })
    assert.deepStrictEqual(bot.verdicts, ['fewer'])
  })

  it('an echo copy adds nothing to the count', () => {
    const bot = make((one) => { one.O(10, 5); one.W(11); one.W(11, F.t0 + seconds(9)); one.O(12, 7) })
    assert.deepStrictEqual(bot.numbering.alerts, [11])
    assert.deepStrictEqual(bot.verdicts, ['fewer'])
  })

  it('a late alert makes the count equal and withdraws the loss', () => {
    const bot = make((one) => { one.O(10, 5); one.O(13, 6) })
    assert.equal(bot.lost.length, 1)
    bot.W(12, F.t0 + seconds(9))
    assert.deepStrictEqual(bot.verdicts, ['equal'])
    assert.equal(bot.hasDoubt, false)
  })

  it('more alerts than the count allows settles nothing', () => {
    const more = make((one) => { one.O(10, 5); one.W(11); one.O(13, 5) })
    assert.deepStrictEqual(more.verdicts, ['more'])
    assert.deepStrictEqual(more.open, [12])
    assert.deepStrictEqual(more.lost, [])

    const turned = make((one) => { one.O(10, 5); one.O(13, 5) })
    assert.equal(turned.hasDoubt, false)
    turned.W(12, F.t0 + seconds(9))
    assert.deepStrictEqual(turned.verdicts, ['more'])
    assert.deepStrictEqual(turned.open, [11])
  })

  it('counts six hours apart are not compared', () => {
    const at = Math.floor(F.t0 / 60_000) * 60_000
    // Something without a count is heard between, so nothing here is a long silence.
    const apart = (later, options = {}) => make((one) => {
      one.O(10, 5, at)
      one.hear(F.forecast({ seq: 11 }), at + hours(3))
      one.hear(F.observations({ seq: 13, timestampMinutes: at / 60_000, alertsSent: 5, ...options }), at + later)
    }).verdicts
    assert.deepStrictEqual(apart(hours(6) - 1000), ['equal'])
    assert.deepStrictEqual(apart(hours(6)), ['none'])
    assert.deepStrictEqual(apart(-1000), ['none'], "received before the first one's time")

    const first = (ts) => make((one) => {
      one.hear(F.observations({ seq: 10, timestampMinutes: ts, alertsSent: 5 }), at)
      one.O(12, 5, at + hours(4))
    })
    assert.deepStrictEqual(first(at / 60_000 - 121).verdicts, ['none'], 'an old ts moves the start back')
    assert.deepStrictEqual(first(at / 60_000 + 10).verdicts, ['equal'])
    assert.equal(first(at / 60_000 + 10).numbering.carriers[0].time, at, 'a ts ahead of its arrival is not believed')
  })

  it('a restart, a carrier without a count, a future time and an unplaced packet each break the chain', () => {
    const breaks = {
      restart: (one) => { one.hear(F.forecast({ seq: 200 })); return 200 },
      'no count': (one) => { one.O(12); return 12 },
      'a future time': (one) => {
        one.hear(F.observations({ seq: 12, timestampMinutes: F.t0Minutes + 60, alertsSent: 5 }))
        return 12
      },
      unplaced: (one) => { one.hear(F.forecast({ seq: 8 })); return 10 }
    }
    for (const [name, breakAt] of Object.entries(breaks)) {
      const bot = make((one) => { one.O(10, 5) })
      const last = breakAt(bot)
      bot.O(last + 2, 5)
      assert.ok(!bot.verdicts.includes('equal'), name)
      assert.equal(bot.hasDoubt, true, name)
      assert.ok(bot.open.includes(bot.numbering.position - 1), name)
      const before = bot.open.length
      bot.O(last + 4, 5)
      assert.equal(bot.verdicts.at(-1), 'equal', name)
      assert.equal(bot.open.length, before, `${name}: only the number between the next two is settled`)
    }
  })

  it('the count wraps', () => {
    const bot = make((one) => {
      one.O(254, 254)
      for (const seq of [255, 256, 257]) one.W(seq)
      one.O(259, 1)
    })
    assert.equal(bot.numbering.position, 259)
    assert.deepStrictEqual(bot.verdicts, ['equal'])
    assert.equal(bot.hasDoubt, false)
  })

  it('a late carrier takes its place in the chain', () => {
    const bot = make((one) => { one.O(10, 5); one.O(16, 6) })
    assert.deepStrictEqual(bot.open, [11, 12, 13, 14, 15])
    bot.O(13, 5, F.t0 + seconds(9))
    assert.deepStrictEqual(bot.numbering.carriers.map((one) => one.position), [10, 13, 16])
    assert.deepStrictEqual(bot.verdicts, ['equal', 'fewer'])
    assert.deepStrictEqual(bot.open, [14, 15])

    // A late one without a count splits the comparison it falls into.
    const split = make((one) => { one.O(10, 5); one.O(13, 5) })
    split.O(12, null, F.t0 + seconds(9))
    assert.deepStrictEqual(split.verdicts, ['none'])
    assert.deepStrictEqual(split.open, [11])

    // Before the first carrier there is nothing to compare it with.
    const first = make((one) => { one.hear(F.forecast({ seq: 10 })); one.O(12, 5) })
    first.O(11, 5, F.t0 + seconds(9))
    assert.deepStrictEqual(first.numbering.carriers.map((one) => one.position), [12])
  })

  it('a list of 24 settles nothing as a list and still carries a count', () => {
    const entries = Array.from({ length: 24 }, (_, index) => [{ event: 3, office: 35, etn: 100 + index }, 60])
    const bot = make((one) => { one.O(8); one.O(10, 5); one.L(13, 5, F.t0 + minutes(10), { entries }) })
    assert.deepStrictEqual(bot.verdicts, ['equal'])
    assert.deepStrictEqual(bot.open, [9])
  })

  it('a loss stays known after its carriers are trimmed', () => {
    const bot = make((one) => { one.O(10, 5); one.O(11, 6) })
    for (let seq = 12; seq < 160; seq += 1) bot.O(seq, 6, F.t0 + seconds(2 * seq))
    assert.ok(bot.numbering.carriers[0].position > 11)
    assert.deepStrictEqual(bot.numbering.lost, { before: 11, noticedAt: F.t0 })
    assert.equal(bot.hasDoubt, true)
    bot.L(160, 6, F.t0 + minutes(10))
    assert.equal(bot.hasDoubt, false)
  })

  it('a queue from another radio settles nothing by count', () => {
    const ten = Math.floor(F.t0 / 60_000) * 60_000
    const nine = ten / 60_000 - 60
    const drained = ten + minutes(30)
    const queued = { isBacklog: true }
    const heardLive = () => make((one) => { one.O(10, 5, ten); one.hear(F.forecast({ seq: 12 }), ten) })
    const old = heardLive()
    old.L(13, 5, drained, { builtMinutes: nine, ...queued })
    old.hear(F.observations({ seq: 14, timestampMinutes: nine, alertsSent: 5 }), drained, queued)
    assert.deepStrictEqual(old.open, [11])

    const newer = heardLive()
    newer.L(13, 5, drained, { builtMinutes: ten / 60_000 + 3, ...queued })
    assert.equal(newer.hasDoubt, false)

    const warned = heardLive()
    warned.W(13, drained, queued)
    warned.hear(F.observations({ seq: 14, timestampMinutes: ten / 60_000 + 5, alertsSent: 6 }), drained, queued)
    assert.deepStrictEqual(warned.verdicts, ['none'])
    assert.deepStrictEqual(warned.numbering.alerts, [])
    assert.deepStrictEqual(warned.open, [11])

    // A list older than the last count held is stale after a long silence too, which drops that count.
    const silent = make((one) => { one.O(10, 5, ten, queued) })
    silent.L(90, 5, ten + hours(7), { builtMinutes: nine, ...queued })
    assert.equal(silent.numbering.unknown.before, 90)
  })
})
