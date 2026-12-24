// The last frame of the bridge's feed this client was given, kept between visits.
//
// The bridge replays its last 200 datagrams to a client that connects without a cursor, which is
// every page load, while the saved state recognises only the last 33 messages as copies. Without
// this, the older ones would read as packets out of order and raise the line about something missed.
//
// It says which replayed frames to drop and nothing else: the numbering in the saved state is not
// touched, so a frame dropped in error leaves its number missing and the next packet raises the gap.

/**
 * Allowance for the browser's clock against the bot's when only the saved state says where the
 * feed got to, so a frame sent just after the page closed is not dropped. Seconds.
 */
const CLOCK_ALLOWANCE = 120

export class BridgeFeedPosition {
  static storageKey = 'meshwx.bridge.position'

  /** @param {{ kv: { get, set, delete } }} options */
  constructor({ kv }) {
    this.kv = kv
    /** `{ botID, cursor, ts }`, `ts` as the bridge sends it (Unix seconds), or null. */
    this.position = null
  }

  async load() {
    let stored = null
    try { stored = await this.kv.get(BridgeFeedPosition.storageKey) } catch { /* as if none was kept */ }
    const isUsable = Number.isInteger(stored?.botID) && Number.isInteger(stored.cursor) && Number.isFinite(stored.ts)
    this.position = isUsable ? { botID: stored.botID, cursor: stored.cursor, ts: stored.ts } : null
  }

  /** Remembers a delivered frame at once and writes it behind. */
  note({ botID, cursor, ts }) {
    this.position = { botID, cursor, ts }
    Promise.resolve(this.kv.set(BridgeFeedPosition.storageKey, this.position)).catch(() => {})
  }

  async forget() {
    this.position = null
    try { await this.kv.delete(BridgeFeedPosition.storageKey) } catch { /* ignored */ }
  }

  /**
   * Up to where a replay has already been received: `{ cursor, ts }`, or null to take all of it.
   * `state` is what is held for the bot. With nothing held the whole replay is wanted. A state
   * with no position beside it is placed by when the bot was last heard, with a null cursor.
   */
  resumeFor({ botID, state }) {
    if (state == null) return null
    if (this.position?.botID === botID) return { cursor: this.position.cursor, ts: this.position.ts }
    if (state.lastHeardAt == null) return null
    return { cursor: null, ts: state.lastHeardAt / 1000 - CLOCK_ALLOWANCE }
  }
}
