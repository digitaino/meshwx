// Packed text in the service (spec §8.1, §11, §17.4, §19.3, §19.5): the capability bit on what is
// sent, which answers are this phone's, the re-ask when a code table is missing, and the assembly.

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { MeshWXPackedText, MeshWXTables, MeshWXText, decode, hexToBytes } from '../src/meshwx/index.js'
import { nodeBundleLoader } from '../src/meshwx/nodeLoader.js'
import {
  InMemoryWeatherStateStore, WeatherBotState, WeatherPartsKind, WeatherRequest, WeatherRequestOutcome,
  WeatherService, WeatherTextAssembly
} from '../src/weather/index.js'
import { WeatherCopy } from '../src/app/WeatherCopy.js'
import { RemoteBotWeatherTransport } from '../src/link/RemoteBotWeatherTransport.js'
import { vector } from './helpers/meshwx-vectors.js'
import * as F from './helpers/weather-fixtures.js'

const tables = await MeshWXTables.load(nodeBundleLoader())
const afd = WeatherRequest.forecastDiscussion({ office: 'EWX' })
const narrative = WeatherRequest.warningText({ identity: 'SV.W.EWX.42' })
/** The fake radio's key starts A1 B2. */
const asker = 0xb2a1

async function makeHarness({ channelRequests = true, bundle = tables } = {}) {
  const transport = await F.makeTransport({ channelRequestsSupported: channelRequests })
  const clock = new F.WeatherTestClock()
  const store = new InMemoryWeatherStateStore()
  const service = new WeatherService({
    transport,
    store,
    now: () => clock.now,
    tables: bundle,
    setTimeout: (fn, milliseconds) => clock.setTimeout(fn, milliseconds),
    clearTimeout: (id) => clock.clearTimeout(id)
  })
  return { transport, clock, store, service, events: F.collectEvents(service) }
}

/** The low byte of the `ts` of a request sent `seconds` after the clock started. */
const askAt = (seconds) => (F.t0 / 1000 + seconds) & 0xff

function packed({ seq, subject = 1, group = 9, index = 0, total = 1, text = 'words', ask = askAt(0), ...rest }) {
  return MeshWXPackedText.make({ seq, bot: F.botID, subject, group, index, total, text, asker, ask, ...rest })
}

/** As decoded by a client without table 7. */
const unreadable = (options) => ({ ...packed(options), table: 7, text: null })

const outcomes = (h) => F.settlements(h.events).map(([, outcome]) => outcome)
const sentTexts = (h) => h.transport.channelSent.map((one) => [one.text, one.readsPackedText])
const reply = async (h, group = 9) => (await h.service.state({ for: F.botID }))?.texts[String(group)]

describe('Packed text requests', () => {
  it('every datagram says this app reads it, the resend too', async () => {
    const h = await makeHarness()
    await h.service.send(WeatherRequest.digest, { to: F.bot })
    await h.clock.advance(10)
    assert.deepStrictEqual(sentTexts(h), [['>d', true], ['>d', true]])
    const rows = h.service.trafficLog.entries().map((entry) => decode(hexToBytes(entry.hex)))
    assert.deepStrictEqual(rows.map((row) => row.flags), [1, 1])
    assert.deepStrictEqual(rows.map((row) => row.seq), [0, 1])
    assert.equal(rows[1].ts, rows[0].ts)
  })

  it('a DM is what it was', async () => {
    const h = await makeHarness({ channelRequests: false })
    const pending = await h.service.send(afd, { to: F.bot })
    assert.equal(h.transport.sent[0].text, '>afd EWX')
    assert.equal(pending.readsPackedText, false)
    assert.deepStrictEqual(pending.tags, [])
  })

  it('a client without a code table does not claim to read it', async () => {
    const h = await makeHarness({ bundle: new MeshWXTables({}) })
    await h.service.send(afd, { to: F.bot })
    assert.deepStrictEqual(sentTexts(h), [['>afd EWX', false]])
  })

  it('the development bridge is told the flag and the tag', async () => {
    const bodies = []
    const bridge = new RemoteBotWeatherTransport({
      fetch: async (_url, { body }) => {
        bodies.push(JSON.parse(body))
        return { ok: true, json: async () => ({ accepted: true }) }
      }
    })
    const ask = { text: '>afd EWX', botID: F.botID, timestamp: F.t0, seq: 3 }
    const sent = await bridge.sendChannelRequest({ ...ask, readsPackedText: true })
    await bridge.sendChannelRequest(ask)
    const { sender, ts } = decode(sent.data)
    assert.deepStrictEqual(bodies, [
      { text: '>afd EWX', client: 'web', packed: true, sender, ts },
      { text: '>afd EWX', client: 'web' }
    ])
    assert.equal(ts, F.t0 / 1000)
  })
})

describe('Packed text answers', () => {
  it("this phone's tag settles its request whatever the words say", async () => {
    const h = await makeHarness()
    await h.service.send(narrative, { to: F.bot })
    // As Text, words that name neither the event nor an area are not taken for the answer.
    await h.service.ingest(MeshWXText.make({ seq: 1, bot: F.botID, subject: 0, group: 1, index: 0, total: 1, text: 'At 645 PM' }))
    assert.deepStrictEqual(outcomes(h), [])
    await h.service.ingest(packed({ seq: 2, subject: 0, text: 'At 645 PM' }))
    assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.answered])
    assert.deepStrictEqual((await reply(h)).request, narrative)
    // And the whole reply is the five-minute rule's answer.
    await h.clock.advance(6)
    assert.equal(await h.service.send(narrative, { to: F.bot }), null)
  })

  it("another phone's answer is kept as overheard and settles nothing", async () => {
    const h = await makeHarness()
    await h.service.send(afd, { to: F.bot })
    await h.service.ingest(packed({ seq: 1, group: 1, asker: asker + 1 }))
    await h.service.ingest(packed({ seq: 2, group: 2, ask: askAt(1) }))
    await h.service.ingest(packed({ seq: 3, group: 3, subject: 2 }))
    await h.service.ingest(packed({ seq: 4, group: 4, bot: 0x0102 }))
    assert.deepStrictEqual(outcomes(h), [])
    const overheard = await reply(h, 1)
    assert.equal(overheard.request, null)
    assert.equal(WeatherTextAssembly.isComplete(overheard), true)
    assert.equal(h.service.pendingRequests().length, 1)
  })

  it('a tag of 0, 0 and a Text are matched by their words', async () => {
    const metar = WeatherRequest.metar({ station: 'KAUS' })
    for (const make of [
      (seq, text) => packed({ seq, subject: 5, group: seq, text, asker: 0, ask: 0 }),
      (seq, text) => MeshWXText.make({ seq, bot: F.botID, subject: 5, group: seq, index: 0, total: 1, text })
    ]) {
      const h = await makeHarness()
      await h.service.send(metar, { to: F.bot })
      await h.service.ingest(make(1, 'METAR KSAT 240051Z 18005KT'))
      assert.deepStrictEqual(outcomes(h), [])
      await h.service.ingest(make(2, 'METAR KAUS 240051Z 18005KT'))
      assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.answered])
    }
  })

  it('an answer to a request by DM is not taken by a tag', async () => {
    const h = await makeHarness({ channelRequests: false })
    await h.service.send(afd, { to: F.bot })
    await h.service.ingest(packed({ seq: 1 }))
    assert.deepStrictEqual(outcomes(h), [])
  })

  // Spec §19.3: the bot takes the second as a copy and answers once, under the first `ts`.
  it("a second ask is settled by the answer carrying the first one's tag", async () => {
    const h = await makeHarness()
    await h.service.send(afd, { to: F.bot })
    await h.clock.advance(5)
    await h.service.send(afd, { to: F.bot })
    await h.clock.advance(1)
    await h.service.ingest(packed({ seq: 1, ask: askAt(0) }))
    assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.answered, WeatherRequestOutcome.answered])
    await h.clock.advance(60)
    assert.equal(h.transport.channelSent.length, 2, 'nothing is sent again')
  })

  it('an earlier tag counts for two minutes, for the same text and bot', async () => {
    const h = await makeHarness()
    const other = { ...F.bot, publicKey: Uint8Array.from([2, 1, ...new Array(30).fill(0x22)]) }
    const tags = async (request, { after, to = F.bot }) => {
      await h.clock.advance(after)
      return (await h.service.send(request, { to })).tags.map((tag) => tag.ask)
    }
    // Each goes unanswered, so it is sent again after 10 s, and that send counts too.
    assert.deepStrictEqual(await tags(afd, { after: 0 }), [askAt(0)])
    assert.deepStrictEqual(await tags(WeatherRequest.forecastDiscussion({ office: 'FWD' }), { after: 20 }), [askAt(20)])
    assert.deepStrictEqual(await tags(afd, { after: 20, to: other }), [askAt(40)])
    assert.deepStrictEqual(
      [...new Set(await tags(WeatherRequest.forecastDiscussion({ office: 'ewx' }), { after: 60 }))],
      [askAt(100), askAt(0)]
    )
    assert.deepStrictEqual(await tags(afd, { after: 131 }), [askAt(231)])
  })
})

describe('A code table this client does not have', () => {
  it('asks once more without the flag, and the Text answers it', async () => {
    const h = await makeHarness()
    const first = await h.service.send(afd, { to: F.bot })
    await h.clock.advance(2)
    const changes = await h.service.ingest(unreadable({ seq: 1, total: 2 }))
    assert.deepStrictEqual(changes, [{ kind: 'textTableMissing', group: 9, table: 7 }])
    await h.service.ingest(unreadable({ seq: 2, index: 1, total: 2 }))
    assert.equal(await reply(h), undefined, 'not stored, so not shown')
    assert.equal(h.transport.channelSent.length, 1, 'not inside five seconds of the last send')

    await h.clock.advance(3)
    assert.deepStrictEqual(sentTexts(h), [['>afd EWX', true], ['>afd EWX', false]])
    const [one, two] = h.transport.channelSent
    assert.equal(two.timestamp, F.t0 + 5000)
    assert.equal(two.seq, one.seq + 1)
    assert.deepStrictEqual(h.service.pendingRequests().map((entry) => entry.id), [first.id])

    // The rest of the answer that could not be read, and the bot's resend of it.
    await h.service.ingest(unreadable({ seq: 3, group: 10 }))
    assert.deepStrictEqual(outcomes(h), [])
    await h.service.ingest(MeshWXText.make({ seq: 4, bot: F.botID, subject: 1, group: 4, index: 0, total: 1, text: 'words' }))
    assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.answered])
    await h.clock.advance(60)
    assert.equal(h.transport.channelSent.length, 2)
  })

  it('the second request is resent like any other, still without the flag', async () => {
    const h = await makeHarness()
    await h.service.send(afd, { to: F.bot })
    await h.clock.advance(12)
    await h.service.ingest(unreadable({ seq: 1 }))
    await h.clock.advance(60)
    assert.deepStrictEqual(
      h.transport.channelSent.map((one) => [one.readsPackedText, (one.timestamp - F.t0) / 1000]),
      [[true, 0], [true, 0], [false, 15], [false, 15]]
    )
    assert.deepStrictEqual(h.transport.channelSent.map((one) => one.seq), [0, 1, 2, 3])
    assert.deepStrictEqual(outcomes(h).map((outcome) => outcome.kind), ['timedOut'])
  })

  it('answered so again, the app says it needs an update', async () => {
    const h = await makeHarness()
    await h.service.send(afd, { to: F.bot })
    await h.service.ingest(unreadable({ seq: 1 }))
    await h.clock.advance(5)
    await h.service.ingest(unreadable({ seq: 2, group: 2, ask: askAt(5) }))
    assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.updateNeeded])
    await h.clock.advance(60)
    assert.equal(h.transport.channelSent.length, 2)
    const status = { kind: 'settled', value: WeatherRequestOutcome.updateNeeded, at: F.t0 }
    assert.match(WeatherCopy.requestStatus(status, { source: 'WX-AUS', now: F.t0 }), /Update the app/)
  })

  it("somebody else's is ignored", async () => {
    const h = await makeHarness()
    await h.service.send(afd, { to: F.bot })
    await h.service.ingest(unreadable({ seq: 1, asker: asker + 1 }))
    await h.service.ingest(unreadable({ seq: 2, asker: 0, ask: 0 }))
    await h.clock.advance(9)
    assert.equal(h.transport.channelSent.length, 1)
    assert.equal(h.service.pendingRequests()[0].readsPackedText, true)
  })

  it('and does not answer a >part', async () => {
    const h = await makeHarness()
    await h.service.send(WeatherRequest.parts({ group: 9, indexes: [1], of: WeatherPartsKind.text({ subject: 1 }) }), { to: F.bot })
    await h.service.ingest(unreadable({ seq: 1, index: 1, total: 2 }))
    assert.deepStrictEqual(outcomes(h), [])
  })
})

describe('Packed text assembly', () => {
  /** The vectors' answer to the vectors' request, over the air: out of order, one chunk lost. */
  it('the parts arrive in any order, and a lost one comes back by >part', async () => {
    const request = vector('request_reads_packed_text').decoded
    const parts = [0, 1, 2, 3].map((index) => vector(`packed_text_afd_cut_chunk${index}`))
    const h = await makeHarness()
    h.transport.senderPrefix = hexToBytes(request.sender)
    h.clock.now = request.ts * 1000
    await h.service.startEventMonitoring()
    const bot = { ...F.bot, publicKey: Uint8Array.from([parts[0].decoded.bot & 0xff, parts[0].decoded.bot >> 8, ...new Array(30).fill(1)]) }
    const hear = async (hex) => {
      h.transport.deliver({ channelIndex: 3, pathLength: 0, dataType: 0xff10, data: hexToBytes(hex), snr: 5 })
      await F.flush()
    }
    const held = async () => (await h.service.state({ for: parts[0].decoded.bot })).texts[String(parts[0].decoded.group)]

    await h.service.send(afd, { to: bot })
    for (const index of [3, 0, 2]) await hear(parts[index].hex)
    assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.answered])
    assert.deepStrictEqual(WeatherTextAssembly.missingIndexes(await held()), [1])
    assert.equal((await held()).wasCut, true)

    await h.clock.advance(20)
    await h.service.send(WeatherRequest.parts({ group: parts[1].decoded.group, indexes: [1], of: WeatherPartsKind.text({ subject: 1 }) }), { to: bot })
    // The same bytes under a new `seq`.
    await hear(((parts[3].decoded.seq + 1) & 0xff).toString(16).padStart(2, '0') + parts[1].hex.slice(2))
    assert.deepStrictEqual(outcomes(h), [WeatherRequestOutcome.answered, WeatherRequestOutcome.answered])
    const whole = await held()
    assert.equal(WeatherTextAssembly.isComplete(whole), true)
    assert.equal(WeatherTextAssembly.orderedChunks(whole).join(''), parts.map((part) => part.decoded.text).join(''))
    assert.deepStrictEqual(whole.request, afd, 'still the discussion that was asked for')
  })

  it('another reply under the same group byte starts over', async () => {
    const h = await makeHarness()
    const chunksAfter = async (message) => {
      await h.service.ingest(message)
      return Object.keys((await reply(h)).chunks)
    }
    const base = { total: 2, index: 0 }
    assert.deepStrictEqual(await chunksAfter(packed({ seq: 1, ...base })), ['0'])
    assert.deepStrictEqual(await chunksAfter(packed({ seq: 2, ...base, index: 1 })), ['0', '1'])
    assert.deepStrictEqual(await chunksAfter(packed({ seq: 3, ...base, index: 1, ask: 1 })), ['1'], 'another request')
    assert.deepStrictEqual(await chunksAfter(packed({ seq: 4, ...base, asker: 7, ask: 1 })), ['0'], 'another phone')
    assert.deepStrictEqual(
      await chunksAfter(MeshWXText.make({ seq: 5, bot: F.botID, subject: 1, group: 9, index: 1, total: 2, text: 'x' })),
      ['1'], 'a Text'
    )
    assert.deepStrictEqual(await chunksAfter(packed({ seq: 6, ...base })), ['0'])
    await h.clock.advance(12 * 60)
    assert.deepStrictEqual(await chunksAfter(packed({ seq: 7, ...base, index: 1 })), ['1'], 'too long after')
  })

  it('a reply survives the store, and one stored by a build before this still loads', async () => {
    const h = await makeHarness()
    await h.service.ingest(packed({ seq: 1, total: 2 }))
    const stored = JSON.parse(JSON.stringify(h.store.states[String(F.botID)]))
    const loaded = WeatherBotState.decode(stored)
    assert.deepStrictEqual(loaded.texts['9'], await reply(h))

    // Written before the table and the tag were kept.
    const old = {
      subject: 1, group: 9, total: 2, chunks: { 0: 'one ' }, firstReceivedAt: F.t0, lastReceivedAt: F.t0,
      request: afd, source: 1, wasCut: false
    }
    const before = WeatherBotState.decode({ ...stored, texts: { 9: old } })
    assert.deepStrictEqual(before.texts['9'], { ...old, table: null, asker: null, ask: null })
    const later = await makeHarness()
    later.store.states = { [F.botID]: before }
    await later.service.ingest(MeshWXText.make({ seq: 2, bot: F.botID, subject: 1, group: 9, index: 1, total: 2, text: 'two' }))
    assert.deepStrictEqual(WeatherTextAssembly.orderedChunks(await reply(later)), ['one ', 'two'])
  })
})
