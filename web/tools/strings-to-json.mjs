// Converts the iOS app's Weather.strings tables into web/strings/<locale>.json.
//
//   node tools/strings-to-json.mjs [path/to/DigitainoMesh]
//
// The iOS table is the first source of user-facing text (docs/PORTING.md §6), so the web client
// says the same words as the phone in all of its locales. Re-run after the app's strings change.
//
// A sentence the web still asks for and the iOS table no longer has moves, in every locale, from
// the table being replaced to `web.weather.<locale>.json`. Those files are the web client's own:
// this tool adds a key to them and never changes or removes one.
import { readFileSync, writeFileSync, readdirSync, existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isAsked, scanSources, specifiers } from './string-keys.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const out = join(here, '../strings')

export const defaultAppRepo = join(here, '../../../DigitainoMesh')

/** Parses an Apple .strings file: `"key" = "value";` with C escapes and comments. */
export function parseStrings(text) {
  const table = {}
  const pair = /"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;/g
  const stripped = text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  for (const m of stripped.matchAll(pair)) table[unescape(m[1])] = unescape(m[2])
  return table
}

function unescape(s) {
  return s.replace(/\\(U[0-9a-fA-F]{4}|u[0-9a-fA-F]{4}|.)/g, (_, c) => {
    if (c[0] === 'U' || c[0] === 'u') return String.fromCharCode(parseInt(c.slice(1), 16))
    return { n: '\n', t: '\t', r: '\r', '"': '"', '\\': '\\', "'": "'" }[c] ?? c
  })
}

const localizationOf = (appRepo) => join(appRepo, 'MC1/Resources/Localization')

/** The iOS tables by locale, or null when the app is not there. */
export function readAppTables(appRepo = defaultAppRepo) {
  const localization = localizationOf(appRepo)
  if (!existsSync(localization)) return null
  const tables = {}
  for (const dir of readdirSync(localization).filter((name) => name.endsWith('.lproj')).sort()) {
    const file = join(localization, dir, 'Weather.strings')
    if (existsSync(file)) tables[dir.replace('.lproj', '')] = parseStrings(readFileSync(file, 'utf8'))
  }
  return tables
}

/**
 * What the two files of one locale become. `previous` is the generated table as it stands, `kept`
 * the web's own, `ios` the app's, `asked` whether the web client can ask for a key.
 */
export function regenerate({ ios, previous, kept, asked }) {
  const report = { moved: [], dropped: [], reworded: [], both: [], unused: [] }
  const own = { ...kept }
  for (const [key, text] of Object.entries(previous)) {
    if (key in ios) {
      if (ios[key] !== text && asked(key)) report.reworded.push(key)
    } else if (key in own) continue
    else if (asked(key)) { own[key] = text; report.moved.push(key) }
    else report.dropped.push(key)
  }
  for (const key of Object.keys(own)) {
    if (key in ios) report.both.push(key)
    else if (!asked(key)) report.unused.push(key)
  }
  return { generated: ios, kept: own, report }
}

export const serialise = (table) => JSON.stringify(table, null, 1) + '\n'

function run(appRepo) {
  const app = readAppTables(appRepo)
  if (app == null) throw new Error(`No iOS app at ${appRepo}; pass its path as the first argument.`)
  if (!app.en) throw new Error('en.lproj/Weather.strings not found')
  const scan = scanSources()
  const read = (name) => (existsSync(join(out, name)) ? JSON.parse(readFileSync(join(out, name), 'utf8')) : {})
  // Everything is worked out before anything is written: `previous` is the only copy of a
  // sentence that is about to move.
  const locales = ['en', ...Object.keys(app).filter((locale) => locale !== 'en')]
  const results = locales.map((locale) => {
    const ios = app[locale]
    const previous = read(`${locale}.json`)
    return { locale, previous, ...regenerate({
      ios, previous, kept: read(`web.weather.${locale}.json`), asked: (key) => isAsked(scan, key),
    }) }
  })
  // The web's own file first, for the same reason.
  for (const { locale, kept, generated } of results) {
    writeFileSync(join(out, `web.weather.${locale}.json`), serialise(kept))
    writeFileSync(join(out, `${locale}.json`), serialise(generated))
    console.log(`${locale}: ${Object.keys(generated).length} keys from iOS, ${Object.keys(kept).length} the web's own`)
  }
  report(results)
}

function report(results) {
  const say = (heading, kind, line = (key) => key) => {
    const byKey = new Map()
    for (const result of results) {
      for (const key of result.report[kind]) byKey.set(key, [...(byKey.get(key) ?? []), result])
    }
    if (byKey.size === 0) return
    console.log(`\n${heading}`)
    for (const [key, from] of byKey) {
      const where = from.length === results.length ? 'every language' : from.map((one) => one.locale).join(', ')
      console.log(`  ${line(key, from[0])} (${where})`)
    }
  }
  say('Gone from iOS and still asked for. Kept in strings/web.weather.<locale>.json:', 'moved')
  say('Gone from iOS and asked for by nothing. Dropped:', 'dropped')
  say('Reworded in iOS and asked for by the web client. Read them where they show:', 'reworded',
    (key, { previous, generated }) => {
      const changed = String(specifiers(previous[key])) !== String(specifiers(generated[key]))
      return `${key}${changed ? ' PLACEHOLDERS CHANGED' : ''}: ${JSON.stringify(previous[key])} -> ${JSON.stringify(generated[key])}`
    })
  say('In iOS and in strings/web.weather.<locale>.json. iOS wins; delete the second, or give the web wording a key of its own under web.:', 'both')
  say('In strings/web.weather.<locale>.json and asked for by nothing. Delete them:', 'unused')
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try { run(resolve(process.argv[2] ?? defaultAppRepo)) }
  catch (error) { console.error(error.message); process.exit(1) }
}
