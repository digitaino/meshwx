// Port of MC1Services/Services/Weather/WeatherListAsks.swift (docs/PORTING.md).

import { WeatherStateReducer } from './WeatherStateReducer.js'

/**
 * This phone's own requests for an alert list (`>d` and a bare `>w`), from the first send until
 * the list arrives: which list is an answer, and whether a gap was noticed since the request
 * went out (spec §17.2). Held in memory only.
 *
 * The bot builds its answer after it receives the request, so everything noticed missing before
 * the send went out before that list was built. That rests on the order of events, so the event
 * itself is recorded: `gapDetectedAt` keeps only the newest gap, and either clock can be set back.
 *
 * An ask is `{ id, botID, sentAt, lastSentAt, isOnAir, gapSinceSend }`:
 *
 * - `id`: the pending request's.
 * - `sentAt`: the first send; used only for the build-time test.
 * - `lastSentAt`: the newest transmission; used only for the lifetime.
 * - `isOnAir`: true once a transmission has been handed to the radio.
 * - `gapSinceSend`: a gap of this bot's was noticed since the first send.
 */
export class WeatherListAsks {
  /** How long after its last transmission a request still waits for its list. Seconds. */
  static lifetime = 2 * 60
  /**
   * How long before the first send a list may say it was built and still be the answer: the
   * margin between the two clocks, and the minute the bot cuts `now` to. Seconds.
   */
  static builtTolerance = WeatherStateReducer.digestMargin + 60

  constructor() {
    /** Oldest first. */
    this.asks = []
  }

  open({ id, botID, at }) {
    this.asks.push({ id, botID, sentAt: at, lastSentAt: at, isOnAir: false, gapSinceSend: false })
  }

  /** A transmission was handed to the radio. Does nothing for an id no longer held. */
  sent({ id, at }) {
    const ask = this.asks.find((one) => one.id === id)
    if (ask == null) return
    ask.isOnAir = true
    ask.lastSentAt = at
  }

  close(id) {
    this.asks = this.asks.filter((one) => one.id !== id)
  }

  /** Marks every ask of that bot's, one not yet on the air included. */
  gapNoticed(botID) {
    for (const ask of this.asks) if (ask.botID === botID) ask.gapSinceSend = true
  }

  forget(botID) {
    this.asks = this.asks.filter((one) => one.botID !== botID)
  }

  /**
   * The ask a list from `botID` built at `builtAt` answers, or null: the oldest one on the air
   * that the list is not too old for. Drops the asks that have waited out their lifetime.
   */
  answering({ botID, builtAt, at }) {
    this.asks = this.asks.filter((one) => Math.abs(at - one.lastSentAt) / 1000 <= WeatherListAsks.lifetime)
    const ask = this.asks.find((one) => one.botID === botID && one.isOnAir
      && builtAt >= one.sentAt - WeatherListAsks.builtTolerance * 1000)
    return ask == null ? null : { ...ask }
  }
}
