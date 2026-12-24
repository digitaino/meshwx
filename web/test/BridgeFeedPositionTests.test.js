// The bridge's replay over a saved state (web only). Each visit is a new transport and a new
// service on the same storage, against one fake bridge with the bot's ring behind it.

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { MeshWXTables, bytesToHex, encode } from '../src/meshwx/index.js'
import { nodeBundleLoader } from '../src/meshwx/nodeLoader.js'
import { KeyValueWeatherStateStore, WeatherService } from '../src/weather/index.js'
import { BridgeFeedPosition, RemoteBotWeatherTransport } from '../src/link/index.js'
import { makeSimulatedRadio } from '../src/link/SimulatedRadio.js'
import { LinkKind, RadioConnection } from '../src/app/RadioConnection.js'
import * as F from './helpers/weather-fixtures.js'

const tables = await MeshWXTables.load(nodeBundleLoader())
const SPACING = 30          // seconds between two datagrams of the fake bot

/** `/api/bridge/stream` and `/api/bridge/info`, over a ring like the bot's. */
class FakeBridge {
  constructor() {
    this.ring = []
    this.cursor = 0
    this.streams = new Set()
    this.fetch = async (url, { signal } = {}) => {
      if (String(url).includes('/api/bridge/info')) {
        // Slower than the stream, as the bot's answer is: it asks its radio first.
        await F.flush(3)
        return Response.json({
          ok: true, name: 'WX-AUS', public_key: bytesToHex(F.botPublicKey), cursor: this.cursor
        })
      }
      if (!String(url).includes('/api/bridge/stream')) throw new Error(`no answer for ${url}`)
      await F.flush(1)
      const since = Number(new URL(url, 'http://localhost').searchParams.get('since') ?? 0)
      const bytes = new TextEncoder()
      const body = new ReadableStream({
        start: (controller) => {
          const write = (frame) => controller.enqueue(bytes.encode(`data: ${JSON.stringify(frame)}\n\n`))
          write({ hello: true })
          for (const frame of this.ring) if (frame.cursor > since) write(frame)
          this.streams.add(write)
          signal?.addEventListener('abort', () => {
            this.streams.delete(write)
            controller.error(new Error('aborted'))
          })
        }
      })
      return new Response(body)
    }
  }

  transmit(message, ts) {
    this.cursor += 1
    const frame = { cursor: this.cursor, ts, data_type: 0xff10, hex: bytesToHex(encode(message)) }
    this.ring = [...this.ring, frame].slice(-200)
    for (const write of this.streams) write(frame)
  }

  /** The bot starts again: an empty ring, and cursors from 1. */
  restart() {
    this.ring = []
    this.cursor = 0
  }
}

function memoryStore() {
  const values = new Map()
  return {
    values,
    get: async (key) => structuredClone(values.get(key) ?? null),
    set: async (key, value) => { values.set(key, structuredClone(value)) },
    delete: async (key) => { values.delete(key) }
  }
}

const observations = (seq) => F.observations({ seq: seq & 0xff, stations: [[202, 60 + (seq % 40)], [860, 84]] })
const start = F.t0 / 1000

/** Packets `from` to `to`, one every `SPACING` seconds from t0. */
function transmit(bridge, from, to) {
  for (let seq = from; seq <= to; seq += 1) bridge.transmit(observations(seq), start + seq * SPACING)
}

/**
 * Loads the page: everything the bridge sends is taken in, then the page is closed again, unless
 * `during` has more to do first. The clock is the time of the last packet.
 */
async function visit({ bridge, kv, at, during = async () => {} }) {
  const log = []
  const feed = new BridgeFeedPosition({ kv })
  await feed.load()
  const transport = new RemoteBotWeatherTransport({
    fetch: bridge.fetch,
    log: (line) => log.push(line),
    feedPosition: {
      resume: async (botID) => feed.resumeFor({ botID, state: await service.state({ for: botID }) }),
      note: (frame) => feed.note(frame)
    }
  })
  const service = new WeatherService({
    transport, tables, now: () => at * 1000,
    store: new KeyValueWeatherStateStore({ storage: kv })
  })
  const loaded = structuredClone(await service.state({ for: F.botID }))
  await service.startEventMonitoring()
  // As the app does it: the link is read while the feed is being opened.
  await transport.linkState()
  await F.flush(60)
  await during()
  await F.flush(60)
  service.stopEventMonitoring()
  await F.flush()
  return { loaded, state: await service.state({ for: F.botID }), feed, log }
}

const endOf = (seq) => start + seq * SPACING

describe('The bridge feed over a saved state', () => {
  it('a reload replays nothing already received', async () => {
    const bridge = new FakeBridge()
    const kv = memoryStore()
    transmit(bridge, 1, 60)
    const first = await visit({ bridge, kv, at: endOf(60) })
    assert.equal(first.state.lastSeq, 60)
    assert.equal(first.state.needsDigest, false)

    const second = await visit({
      bridge, kv, at: endOf(62), during: async () => transmit(bridge, 61, 61)
    })
    assert.equal(second.state.needsDigest, false)
    assert.equal(second.state.lastSeq, 61)
    assert.equal(second.log.filter((line) => line === 'bridge feed: skipped 60 datagram(s) already received').length, 1)

    const third = await visit({ bridge, kv, at: endOf(63) })
    assert.equal(third.state.needsDigest, false)
    assert.deepStrictEqual(third.state, third.loaded, 'nothing was applied')
  })

  it('what was sent while the page was closed is delivered', async () => {
    const bridge = new FakeBridge()
    const kv = memoryStore()
    transmit(bridge, 1, 60)
    await visit({ bridge, kv, at: endOf(60) })
    transmit(bridge, 61, 65)
    const second = await visit({ bridge, kv, at: endOf(65) })
    assert.equal(second.state.lastSeq, 65)
    assert.equal(second.state.needsDigest, false)

    transmit(bridge, 67, 68)
    const third = await visit({ bridge, kv, at: endOf(68) })
    assert.equal(third.state.lastSeq, 68)
    assert.equal(third.state.needsDigest, true, '66 never came')

    // The bot's clock was set back: an earlier time on a cursor not seen before is a new frame.
    bridge.transmit(observations(69), endOf(10))
    const fourth = await visit({ bridge, kv, at: endOf(69) })
    assert.equal(fourth.state.lastSeq, 69)
  })

  it('after a bot restart low cursors with later times are delivered', async () => {
    const bridge = new FakeBridge()
    const kv = memoryStore()
    transmit(bridge, 1, 60)
    await visit({ bridge, kv, at: endOf(60) })
    bridge.restart()
    transmit(bridge, 61, 63)
    const second = await visit({ bridge, kv, at: endOf(63) })
    assert.equal(second.state.lastSeq, 63)
    assert.equal(second.state.needsDigest, false)
    assert.deepStrictEqual(second.feed.position, { botID: F.botID, cursor: 3, ts: endOf(63) })
  })

  it('a saved state without a position does not raise the line', async () => {
    const bridge = new FakeBridge()
    const kv = memoryStore()
    transmit(bridge, 1, 60)
    await visit({ bridge, kv, at: endOf(60) })
    await kv.delete(BridgeFeedPosition.storageKey)
    const second = await visit({ bridge, kv, at: endOf(61) })
    assert.equal(second.state.needsDigest, false)
    assert.deepStrictEqual(second.state, second.loaded)

    // Stamped a minute before the state's last heard time by a bot whose clock is behind.
    await kv.delete(BridgeFeedPosition.storageKey)
    bridge.transmit(observations(61), endOf(60) - 60)
    const third = await visit({ bridge, kv, at: endOf(61) })
    assert.equal(third.state.lastSeq, 61)
    assert.equal(third.state.needsDigest, false)
  })

  it('with nothing held the whole ring is taken', async () => {
    const bridge = new FakeBridge()
    const kv = memoryStore()
    await kv.set(BridgeFeedPosition.storageKey, { botID: F.botID, cursor: 60, ts: endOf(60) })
    transmit(bridge, 1, 60)
    const only = await visit({ bridge, kv, at: endOf(60) })
    assert.equal(only.loaded, null)
    assert.equal(only.state.recentMessages.length, 33)
    assert.equal(only.state.lastSeq, 60)
    assert.deepStrictEqual(only.log.filter((line) => line.includes('skipped')), [])
  })

  it('the simulated radio skips the same frames', async () => {
    const bridge = new FakeBridge()
    transmit(bridge, 1, 60)
    const original = globalThis.fetch
    globalThis.fetch = bridge.fetch
    try {
      const noted = []
      const radio = await makeSimulatedRadio({
        feedPosition: {
          resume: async (botID) => {
            assert.equal(botID, F.botID)
            return { cursor: 58, ts: endOf(58) }
          },
          note: (frame) => noted.push(frame)
        }
      })
      const delivered = []
      radio.deliverChannelData = (item) => delivered.push(item)
      await radio.connect()
      await F.flush(60)
      await radio.disconnect()
      assert.equal(delivered.length, 2)
      assert.deepStrictEqual(noted.map((frame) => frame.cursor), [59, 60])
    } finally {
      globalThis.fetch = original
    }
  })

  it('another kind of link forgets the position', async () => {
    const original = globalThis.fetch
    globalThis.fetch = async () => { throw new Error('offline') }
    try {
      for (const [kind, isKept] of [
        [LinkKind.bridge, true], [LinkKind.bluetooth, false], [LinkKind.serial, false], [LinkKind.demo, false]
      ]) {
        const kv = memoryStore()
        const position = { botID: F.botID, cursor: 60, ts: endOf(60) }
        await kv.set(BridgeFeedPosition.storageKey, position)
        const connection = new RadioConnection({
          weatherService: new WeatherService({ transport: null, tables, store: new KeyValueWeatherStateStore({ storage: kv }) }),
          kv, location: null
        })
        await connection.bridgePosition.load()
        await connection.connect(kind).catch(() => {})
        await connection.disconnect()
        assert.deepStrictEqual(await kv.get(BridgeFeedPosition.storageKey), isKept ? position : null, kind)
      }
    } finally {
      globalThis.fetch = original
    }
  })
})
