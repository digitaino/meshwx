# Porting rules: Swift to JavaScript

The web client is a port of the iOS app's weather tool, layer for layer. Several
people (and agents) port different layers at the same time, so the mapping from
Swift to JavaScript is mechanical and fixed here. Two modules written apart must
call each other correctly without either author reading the other's code. When
a rule below is awkward, follow it anyway and leave a note; do not invent a
local convention.

Source of truth, in this order: the wire spec (`docs/MeshWX_v5_Spec.md`, whose Part 2 is the
client rules both clients follow), the test vectors (`docs/meshwx_v5_vectors.json`), the iOS
screen spec (`DigitainoMesh/docs/MESHWX_UI.md`, `docs/MESHWX.md`), then the Swift source.

## 1. Runtime

- Plain ES modules, no bundler, no transpiler, no runtime dependencies. Target
  is current Chromium (desktop and Android). Node 22+ runs the tests.
- Code under `src/meshwx`, `src/weather`, `src/screen` and `src/radio` is
  **pure**: no DOM, no `window`, no `fetch`, no `localStorage`. Anything from
  the platform is injected (a loader function, a clock, a store). These layers
  must import and run under `node --test`.
- Only `src/ui`, `src/app`, `src/platform` and `src/link` may touch browser APIs.
- Tests: `node:test` and `node:assert/strict`, one file per ported Swift test
  file, in `web/test/<SwiftTestFileName>.test.js`. Port the Swift tests, do not
  paraphrase them: same cases, same numbers.
- Comments: keep the Swift doc comments that explain *why* (they record owner
  decisions and field failures). Drop comments that only restate Swift syntax.

## 2. Files and names

- One JS module per Swift file, same base name: `WeatherConditions.swift` →
  `src/screen/WeatherConditions.js`. Directories:

  | Swift | JS |
  |---|---|
  | `MC1Services/Sources/MeshWX/*` | `src/meshwx/` |
  | `MC1Services/Sources/MC1Services/Services/Weather/*.swift` | `src/weather/` |
  | `MC1Services/Sources/MC1Services/Services/Weather/Screen/*` | `src/screen/` |
  | `MeshCore/Sources/MeshCore/*` (the parts we need) | `src/radio/` |
  | `MC1/Views/Tools/Weather/*` (model, builder, copy, formatting) | `src/app/` |
  | `MC1/Views/Tools/Weather/*View.swift` | `src/ui/` |

- Every type keeps its Swift name and is a **named export** of its file's
  module. Each directory has an `index.js` that re-exports everything in it, so
  other layers import from `../meshwx/index.js`, never from a file inside
  another layer.
- Function, property and enum case names are the Swift names, unchanged
  (`lowerCamelCase`).

## 3. Types

- **A Swift struct that is data** is a plain JSON-serialisable object with the
  Swift property names. No classes for data, no methods on data, no
  `undefined` fields: an absent optional is `null` or omitted, and readers
  accept both (`x == null`).
- **Computed properties and methods of a data struct** become functions on the
  exported namespace object, taking the value first:
  `stored.expiresAt` → `WeatherStoredWarning.expiresAt(stored)`. A Swift
  `mutating func` returns the new value instead of mutating (copy the fields
  you change); reducers stay pure.
- **A type that is only static functions** (`enum WeatherConditions { static
  func make … }`) is an exported object of functions:
  `export const WeatherConditions = { make({…}) {…} }`.
- **Initialisers** become `Type.make({...})`, filling the Swift defaults.
- **Actors and classes with state** (`WeatherService`, the stores, the radio
  session) are JS classes. `AsyncStream` becomes either an `EventTarget`-style
  `subscribe(fn) → unsubscribe` or an async iterator; say which in the class
  comment. Prefer `subscribe`.
- **Enums without associated values** are the case name as a string:
  `.outside` → `'outside'`. Export the list when it is iterated:
  `export const WeatherCoverageVerdict = Object.freeze({ inside: 'inside', … })`.
  Enums with a raw value used on the wire keep the raw number and export a
  name table.
- **Enums with associated values** are objects with `kind` set to the case
  name and the associated values under their Swift labels; an unlabelled value
  is `value` (a second one `value2`): `.nearby(reading, nearer: x)` →
  `{ kind: 'nearby', value: reading, nearer: x }`.
- **Optionals**: `null`. **Tuples**: objects with the labels as keys.
- **`Date`** is a number, **milliseconds since the Unix epoch**, everywhere.
  `TimeInterval` stays **seconds**, as in Swift, so conversions are explicit:
  `date + seconds * 1000`. `Date(unixMinutes: m)` is `m * 60000`. Every rule
  that needs "now" takes `now` as a parameter; nothing pure calls `Date.now()`.
- **`Data`** is a `Uint8Array`. Hex strings are lower case without separators.
- **Fixed-width arithmetic**: `&+`/`&-` on `UInt8` is `(a + b) & 0xff`.
  `UInt64` fingerprints are `BigInt` only if the Swift needs all 64 bits;
  otherwise use a string key.
- **Dictionaries**: a plain object keyed by string when the value is persisted
  or crosses a module boundary; a `Map` is fine inside one function. Keys:
  - warning identity `(event, office, etn)` → `"<event>.<office>.<etn>"`,
    decimal numbers, e.g. `"3.35.42"` (`MeshWXWarningIdentity.key(identity)`).
  - bot id, station index, point index, text group: `String(number)`.
- **Sets** are arrays without duplicates when persisted, `Set` otherwise.

## 4. Functions

- A Swift function whose parameters all have labels takes **one object** with
  those labels as keys: `make(place:states:now:)` → `make({ place, states, now })`.
- A leading unlabelled parameter stays positional, before the object:
  `apply(_ message:, to state:, now:)` → `apply(message, { to, now })`.
  When the label and the local name differ, the **label** is the key.
- `throws` throws an `Error` subclass named like the Swift error type, with
  `kind` set to the case name.
- `async` stays `async`.

## 5. Decoded wire messages

The one place that does **not** follow the Swift names. `decode(bytes)` returns
exactly the `decoded` object of `docs/meshwx_v5_vectors.json` (snake_case keys:
`expires_min`, `issued_min`, `areas`, `temp_f` …), and `encode(object)` returns
the vector's bytes. Wherever the Swift holds a `MeshWXWarning`, `MeshWXDigest`,
`MeshWXStationObservation`, `MeshWXForecast`, `MeshWXCoverage`,
`MeshWXAreaSweep.Entry` and so on, the JS holds that decoded object (or the
element of its array). So Swift `stored.warning.expiresMinutes` is JS
`stored.warning.expires_min`. The mapping of Swift field → vector key is listed
at the top of `src/meshwx/MeshWXMessage.js`; read it before touching a message.

Everything around the message keeps Swift names: `WeatherStoredWarning` is
`{ warning, receivedAt, updateCount, seq, issuedAt, source, beginsAt }`.

`WeatherNumbering` (`src/weather/WeatherNumbering.js`) is which of a bot's packet numbers are missing
and what its alert count says about them (spec §17.2, §17.8). The value is plain JSON under
`WeatherBotState.numbering`, never null, with the Swift field names and its dates in milliseconds;
the functions take it first and return a new one. `needsDigest` and `gapDetectedAt` are written from
it for an older version that reads the saved state, and nothing reads them. The Swift properties
`isWaiting(at:)`, `hasLostAlert(at:)`, `missedSince(at:)` and `cautionDueAt(at:)` of a bot's state are
`WeatherBotState.isWaiting(state, { at })` and so on, and `raiseUnknown(state, { at })` returns the new
state.

`source` is the spec's number (0 unstated, 1 GOES, 2 internet, 3 mixed).

A Packed text chunk (type 13, spec §8.1) decodes to a Text chunk's keys plus `table`, `asker` and
`ask`, its words already read, under the name `packed_text`. Code that handles a text reply asks
`MeshWXPackedText.isReadableChunk(message)`, which is true for both types, and the assembly behind
it (`WeatherTextAssembly`) is one. `text` is `null` when the client does not hold the code table;
such a chunk is never stored. There is no encoder for the type: only a bot writes it.

`asker` and `ask` are the request tag. `WeatherService` matches a Packed text to its request by the
tag and reads its words only when the tag is 0, 0 (spec §19.3). It takes the tag from the datagram
`sendChannelRequest` returns (`MeshWXPackedText.tagOfRequest`), so a transport that sends a Request
with `readsPackedText` returns the bytes it sent, as `data`.

## 6. Strings

All user-facing text comes from the string tables in `web/strings/`. Never type
English into a module. Call `t('weather.areaMap.title')` or
`t('weather.alert.until', time)` from `src/l10n.js`; arguments fill `%@`, `%d`,
`%1$@` in order. `t` throws on an unknown key under test. Swift
`L10n.Weather.Weather.AreaMap.title` is key `weather.areaMap.title` (SwiftGen
capitalised each segment; the key in the `.strings` file is authoritative, look
it up).

There are three kinds of table:

| File | Holds | Written by |
|---|---|---|
| `<locale>.json` | the iOS app's `Weather.strings`, whole, in eleven languages | `tools/strings-to-json.mjs`; never edit one |
| `web.weather.<locale>.json` | `weather.` keys the web screens use and the iOS table does not have, in eleven languages | the same tool adds a key; everything else is by hand |
| `web.en.json`, `web.<screen>.en.json` | text only the web needs (Bluetooth pairing, "Connect a radio"), under a `web.` key, in English | by hand |

The tables merge in the order `tableFiles` in `src/l10n.js` gives them, and a
later one wins: the `web.` tables, `web.weather.<locale>.json`,
`<locale>.json`. A key a language does not have is read from the English
tables. The boot (`loadTables`) and the tests (`readTable`) both go through
that list. The packaging tools and the single-file build carry every file in
`web/strings/` as it is, and `sw.js` fetches the `web.weather.` ones when it
installs. A new table for a screen goes in `WEB_TABLES`.

Run `npm run strings` in `web/` after the app's strings change. A second run
changes nothing. A key that is gone from iOS stays with the web client while
anything in `web/src` asks for it: the tool moves its sentence, in every
language, to `web.weather.<locale>.json`. It never changes or removes an entry
there. Its report names:

- every key it moved, and every one it dropped because nothing asks for it;
- every sentence the web uses that iOS reworded, and whether its placeholders
  changed. Read each on the screen it appears on;
- every entry of `web.weather.<locale>.json` that iOS has again or that nothing
  asks for. Delete it by hand.

Where the iOS wording of a key is false on the web (it names a pull, or a
button the page does not have), the web's wording gets a key of its own under
`web.` and the code asks for that one, as `web.place.emptyAsk` stands in for
`weather.empty.ask`. The iOS table wins over an entry with the same key.

`test/Strings.test.js` checks the tables against the code:
`tools/string-keys.mjs` reads every key `web/src` can ask for. A key built from
a template (`` `weather.tornadoTag.${word}` ``) has its members listed in the
test. With the iOS app beside this repository, the test also checks that the
committed tables are what the tool makes.

## 7. What not to port

Notifications plumbing (`UNUserNotificationCenter`), SwiftUI layout code,
`OSLog`, SwiftData, the DEBUG simulator bridge wiring. Port the *rules* those
files contain (what notifies, what a row says), not the iOS mechanism.

## 8. The two singletons: tables and outlines

Swift reads the bundle synchronously on first use. A browser cannot, so:

- **`MeshWXTables`** is a class. `await MeshWXTables.load(loader)` reads every
  JSON table, builds the instance, stores it in `MeshWXTables.shared` and
  returns it. After that every lookup is **synchronous**, exactly as in Swift.
  Wherever Swift has a parameter `tables: MeshWXTables = .shared`, JS has
  `tables = MeshWXTables.shared` in the options object.
- **The code tables of Packed text** (`text_table_<n>.json`, spec §16.4) load with the others.
  `MeshWXTables.from` checks each against the SHA-256 in `protocol.json` and drops one that does
  not match; `textTable({ number })` builds the codes on first use. `readsPackedText` is what a
  Request may claim (flags bit 0): a client without a table sends the bit clear and gets Text.
  `decode(bytes)` reads the tables from `MeshWXTables.shared`.
- **`MeshWXGeometry`** is a class; `MeshWXGeometry.shared` exists from import
  (constructed with the loader given to `MeshWXGeometry.configure(loader)`).
  The two GeoJSON files (14 MB) load only through `await geometry.preload()`
  (both) or `preloadZones()` / `preloadCounties()`. Until a file has loaded,
  lookups that need it answer "not known" the way the Swift does for a missing
  file (`null`, or an empty list), and `isZoneFileLoaded` / `isCountyFileLoaded`
  say so. Callers already treat that as *checking*, never as "not here".
- **`loader`** is `async (fileName) => parsedJSON`, e.g. `loader('index.json')`.
  `src/meshwx/nodeLoader.js` exports `nodeBundleLoader()` for tests, reading
  `meshcore_weather/client_data/` from the repository; the browser's loader
  fetches `./data/<fileName>`. Tests that need tables start with
  `await MeshWXTables.load(nodeBundleLoader())`.

## 9. Layer boundaries

```
ui  →  app  →  screen  →  weather  →  meshwx
               link  →  radio
               app   →  link, platform
               ui    →  radio, but only its pure rules
```

A layer imports only from layers to its right (and `src/l10n.js`). `weather`
never imports `radio`: the service talks to a `WeatherTransport` (the port of
the Swift protocol of that name), and `src/link/` holds the implementations —
the bot's debug bridge, a replay of recorded datagrams, and the radio.

The radio settings screen (`src/ui/radio/RadioSettingsView.js`) is the one
screen that imports `src/radio`, for the preset table, the firmware's ranges,
the heard-event tally and the name of an error code. Rules and names only:
a screen never holds a session or builds a packet, and every byte it causes
goes through `RadioConnection`.

## 10. Deviations in behaviour

Where the web client does something the iOS app does not, by decision:

- **The bridge's replay.** A page load has the bot's debug bridge send its last 200 datagrams again,
  while the saved state recognises the last 33 messages as copies. `BridgeFeedPosition`
  (`src/link/`, storage key `meshwx.bridge.position`) keeps the cursor and time of the last frame
  delivered, and `RemoteBotWeatherTransport` drops a replayed frame at or before both. With a state
  and no position, the time the bot was last heard less two minutes stands in for it. Connecting a
  radio or the recorded data forgets the position. The iOS bridge has no such rule.
- **The lines about something missed have no time limit.** `WeatherAlertStatus.gapBot` counts what was
  missed from a bot however long ago the bot was heard. On iOS it counts while the bot was heard live
  in the last three hours, or while the status rests on its list.
- **Where the lines about something missed show.** `listedAlert`, `lostAlert` and `missedSomething` are
  the status card of the alerts list (`WeatherAlertsListView`, `AlertStatusRow`: text, caption,
  button), and the radio row at the foot of a place page is orange from the first second. The web has
  no alerts row on Now, no Map title, no Tools card and no status on the radio's page.
  `weather.radio.missedDetail` is in the string files and unused.
- **The 1 degree radar tile is not ported.** Type 14 is decoded and shown as a row of the traffic
  list; it is not stored, drawn or asked for. The radar screens here pick the smallest square first,
  so a stored one would take over the place card with a quarter of its ground.
- **The button for the last hour of radar** says "Ask for the last hour" (`weather.radar.loop.askWeb`),
  like the other buttons of this radar screen. The app's button is `weather.radar.loop.ask`.
- **The debug log.** What Swift writes to its logger (`WeatherNumberingLog`), `WeatherService` hands
  to its `log` option, which `src/app/main.js` sends to the console and the dev server.
