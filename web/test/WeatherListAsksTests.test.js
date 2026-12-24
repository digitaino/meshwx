// Port of MC1ServicesTests/Weather/WeatherListAsksTests.swift (docs/PORTING.md).

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { WeatherListAsks } from '../src/weather/index.js'
import * as F from './helpers/weather-fixtures.js'

const otherID = 0x0102
const seconds = (value) => value * 1000

function opened(...asks) {
  const list = new WeatherListAsks()
  for (const { id, botID = F.botID, at = F.t0, isSent = true } of asks) {
    list.open({ id, botID, at })
    if (isSent) list.sent({ id, at })
  }
  return list
}

const answering = (list, { botID = F.botID, builtAt = F.t0, at = F.t0 + seconds(3) } = {}) =>
  list.answering({ botID, builtAt, at })

describe('WeatherListAsks', () => {
  it('the oldest request on the air is the one a list answers', () => {
    const list = opened({ id: 'first' }, { id: 'second', at: F.t0 + seconds(6) }, { id: 'other', botID: otherID })
    const at = F.t0 + seconds(8)
    assert.equal(answering(list, { at }).id, 'first')
    list.close('first')
    assert.equal(answering(list, { at }).id, 'second')
    list.close('second')
    assert.equal(answering(list, { at }), null)
    assert.equal(answering(list, { botID: otherID, at }).id, 'other')
  })

  it('a request not yet on the air answers for nothing but sees a gap', () => {
    const list = opened({ id: 'one', isSent: false })
    assert.equal(answering(list), null)
    list.gapNoticed(F.botID)
    list.sent({ id: 'one', at: F.t0 })
    assert.equal(answering(list).gapSinceSend, true)
  })

  it('a request stops waiting two minutes after its last transmission', () => {
    const list = opened({ id: 'one' })
    assert.equal(answering(list, { at: F.t0 + seconds(120) }).id, 'one')
    list.sent({ id: 'one', at: F.t0 + seconds(10) })
    assert.equal(answering(list, { at: F.t0 + seconds(130) }).id, 'one')
    assert.equal(answering(list, { at: F.t0 + seconds(130) }).sentAt, F.t0, 'the first send')
    assert.equal(answering(list, { at: F.t0 + seconds(131) }), null)
    assert.deepStrictEqual(list.asks, [])
    list.sent({ id: 'one', at: F.t0 + seconds(131) })
    assert.deepStrictEqual(list.asks, [], 'an id no longer held stays gone')
  })

  it("a gap marks only that bot's requests", () => {
    const list = opened({ id: 'one' }, { id: 'other', botID: otherID })
    list.gapNoticed(F.botID)
    assert.equal(answering(list).gapSinceSend, true)
    assert.equal(answering(list, { botID: otherID }).gapSinceSend, false)
    list.forget(F.botID)
    assert.equal(answering(list), null)
    assert.equal(answering(list, { botID: otherID }).id, 'other')
  })

  it('a list built more than three minutes before the request does not answer it', () => {
    const list = opened({ id: 'one' })
    assert.equal(answering(list, { builtAt: F.t0 - seconds(181) }), null)
    assert.equal(answering(list, { builtAt: F.t0 - seconds(180) }).id, 'one')
  })
})
