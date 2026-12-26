// The string tables against the code that reads them (docs/PORTING.md §6). A key that is missing
// shows its own name on a screen, and one missing in a single language shows English there; neither
// fails anything else in this suite, which reads the English table.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { LOCALES, WEB_TABLES, loadTables, readTable, tableFiles } from '../src/l10n.js'
import { argumentCount, isAsked, scanSources, specifiers } from '../tools/string-keys.mjs'
import { readAppTables, regenerate, serialise } from '../tools/strings-to-json.mjs'

const directory = new URL('../strings/', import.meta.url)
const text = (name) => readFileSync(new URL(name, directory), 'utf8')
const file = (name) => JSON.parse(text(name))
const scan = scanSources()
const english = readTable('en')
const others = LOCALES.filter((locale) => locale !== 'en')

/** Quoted in `src/` and spelt like a key: storage keys, test ids, and patterns named in comments. */
const NOT_KEYS = new Set([
  'weather.savedPlaces', 'weather.alertSubscriptions', 'weather.lastPosition', 'weather.alertPosts',
  'weather.requestLog', 'weather.preferredBotID', 'weather.areaSelection', 'weather.state', 'weather.traffic',
  'weather.page.caption', 'weather.honestyLine', 'weather.warningBanner', 'weather.update.caption',
  'web.', 'web.notifications.*', 'weather.traffic.subject.*',
])

/** Every key built from a template, and what can fill it. */
const FAMILIES = {
  'weather.tornadoTag.': ['possible', 'radarIndicated', 'observed'],
  'weather.floodSourceTag.': ['radar', 'radarAndGauge', 'observed'],
  'weather.floodDamageTag.': ['considerable', 'catastrophic'],
  'weather.radar.level.': ['light', 'moderate', 'heavy'],
  'web.radiosettings.region.': ['northAmerica', 'southAmerica', 'europe', 'asia', 'oceania'],
  'web.radiosettings.invalid.': [
    'frequency', 'bandwidth', 'spreadingFactor', 'codingRate', 'latitude', 'longitude', 'other',
  ],
}

const asked = [
  ...[...scan.literals.keys()].filter((key) => !NOT_KEYS.has(key)),
  ...Object.entries(FAMILIES).flatMap(([prefix, members]) => members.map((member) => prefix + member)),
]

test('every key the client can ask for is in English', () => {
  assert.ok(asked.length > 600, 'the scan found too little to be checking anything')
  assert.deepEqual(asked.filter((key) => !(key in english)), [])
})

test('every weather key the client can ask for is in every language', () => {
  // `web.` keys are in English only, and every language falls back to it.
  const wanted = asked.filter((key) => key.startsWith('weather.'))
  for (const locale of others) {
    const table = readTable(locale)
    assert.deepEqual(wanted.filter((key) => !(key in table)), [], locale)
  }
})

test('the scan can read every call', () => {
  assert.deepEqual([...scan.families.keys()].sort(), Object.keys(FAMILIES).sort())
  // `titleKey` is a column of literals in `src/ui/place/support.js`; `key` is `safe` in the boot,
  // whose callers pass literals, and the definition of `t` itself.
  assert.deepEqual(scan.unread.map(({ file: name, first }) => `${name}: ${first}`).sort(), [
    'app/main.js: key', 'l10n.js: key', 'ui/place/WeatherPlacePageView.js: product.titleKey',
  ])
})

test('every call passes as many arguments as its sentence has places for', () => {
  const wrong = scan.calls
    .filter(({ key, count }) => count != null && key in english && count !== argumentCount(english[key]))
    .map(({ file: name, key, count }) => `${name}: ${key} is given ${count}: ${english[key]}`)
  assert.deepEqual(wrong, [])
})

test('the placeholders of every sentence agree with the English', () => {
  for (const locale of others) {
    for (const [key, sentence] of Object.entries(readTable(locale))) {
      if (key in english) assert.deepEqual(specifiers(sentence), specifiers(english[key]), `${locale} ${key}`)
    }
  }
})

test('the web client’s own weather sentences are asked for, and iOS has none of them', () => {
  const keys = Object.keys(file('web.weather.en.json'))
  for (const locale of LOCALES) {
    const own = Object.keys(file(`web.weather.${locale}.json`))
    const ios = file(`${locale}.json`)
    if (locale !== 'en') assert.deepEqual(keys.filter((key) => !own.includes(key) && !(key in ios)), [], locale)
    assert.deepEqual(own.filter((key) => !key.startsWith('weather.')), [], locale)
    assert.deepEqual(own.filter((key) => key in ios), [], `${locale}: iOS wins, so the web wording is never shown`)
    assert.deepEqual(own.filter((key) => !isAsked(scan, key)), [], `${locale}: nothing asks for these`)
  }
  for (const name of WEB_TABLES) {
    assert.deepEqual(Object.keys(file(name)).filter((key) => !key.startsWith('web.')), [], name)
  }
})

test('the boot merges what the tests read, and the iOS table wins', async () => {
  for (const locale of LOCALES) {
    assert.deepEqual(await loadTables(locale, async (name) => file(name)), [readTable(locale), english], locale)
  }
  const files = {
    'web.weather.de.json': { a: 'web', b: 'web' }, 'de.json': { a: 'iOS' }, 'en.json': { c: 'English' },
  }
  const read = async (name) => files[name] ?? assert.fail(`no ${name}`)
  assert.deepEqual(await loadTables('de', read), [{ a: 'iOS', b: 'web' }, { c: 'English' }])
  assert.deepEqual(await loadTables('fr', read), [{}, { c: 'English' }])
  delete files['en.json']
  await assert.rejects(loadTables('de', read), /no en\.json/)
})

test('the client reads every file in strings/, and the worker keeps the web’s own', async () => {
  assert.deepEqual(readdirSync(directory).filter((name) => name.endsWith('.json')).sort(),
    LOCALES.flatMap(tableFiles).sort())
  const worker = readFileSync(new URL('../sw.js', import.meta.url), 'utf8')
  let install, installed, kept
  const self = { addEventListener: (type, run) => { if (type === 'install') install = run }, skipWaiting() {} }
  const caches = { open: async () => ({ addAll: async (names) => { kept = names } }) }
  new Function('self', 'caches', worker)(self, caches)
  install({ waitUntil: (work) => { installed = work } })
  await installed
  assert.deepEqual(kept.filter((name) => name.startsWith('strings/')),
    LOCALES.map((locale) => `strings/web.weather.${locale}.json`))
})

test('a sentence iOS drops stays with the web client while something asks for it', () => {
  const previous = { 'weather.a': 'Asked %@', 'weather.b': 'Not asked', 'weather.c': 'Old' }
  const ios = { 'weather.c': 'New', 'weather.d': 'Added' }
  const isAskedHere = (key) => key !== 'weather.b'
  const first = regenerate({ ios, previous, kept: { 'weather.k': 'Kept' }, asked: isAskedHere })
  assert.deepEqual(first.generated, ios)
  assert.deepEqual(first.kept, { 'weather.k': 'Kept', 'weather.a': 'Asked %@' })
  assert.deepEqual(first.report, {
    moved: ['weather.a'], dropped: ['weather.b'], reworded: ['weather.c'], both: [], unused: [],
  })
  const second = regenerate({ ios, previous: first.generated, kept: first.kept, asked: isAskedHere })
  assert.deepEqual([second.generated, second.kept], [first.generated, first.kept])
  assert.ok(Object.values(second.report).every((list) => list.length === 0))
})

test('the button for the last hour of radar has the web client’s own words', () => {
  assert.ok(isAsked(scan, 'weather.radar.loop.askWeb'))
  assert.ok(!scan.literals.has('weather.radar.loop.ask'))
  assert.equal(english['weather.radar.loop.askWeb'], 'Ask for the last hour')
  for (const locale of LOCALES) assert.ok(file(`web.weather.${locale}.json`)['weather.radar.loop.askWeb'], locale)
})

test('an entry of the web’s own is never changed, whatever iOS does', () => {
  const kept = { 'weather.a': 'The web wording', 'weather.b': 'Nothing asks' }
  const { kept: after, report } = regenerate({
    ios: { 'weather.a': 'The iOS wording' }, previous: { 'weather.b': 'Older' }, kept, asked: (key) => key === 'weather.a',
  })
  assert.deepEqual(after, kept)
  assert.deepEqual([report.both, report.unused], [['weather.a'], ['weather.b']])
})

const app = readAppTables()
test('the committed tables are what the generator makes', { skip: app == null && 'no iOS app beside this repository' }, () => {
  assert.deepEqual(Object.keys(app).sort(), [...LOCALES].sort())
  for (const locale of LOCALES) {
    const { generated, kept } = regenerate({
      ios: app[locale], previous: file(`${locale}.json`), kept: file(`web.weather.${locale}.json`),
      asked: (key) => isAsked(scan, key),
    })
    // `ok`, not `equal`: the difference is the generator's to print.
    assert.ok(serialise(generated) === text(`${locale}.json`) && serialise(kept) === text(`web.weather.${locale}.json`),
      `${locale}: the app's Weather.strings has moved on. Run \`npm run strings\` in web/ and read its report.`)
  }
})
