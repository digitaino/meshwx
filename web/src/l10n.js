// User-facing text. The tables are the iOS app's Weather.strings, converted by
// tools/strings-to-json.mjs, and the web client's own (docs/PORTING.md §6).
//
// In the browser the app loads the tables at boot and hands them to `setStrings`. Under Node (the
// tests) the English ones are read from disk on first use, so a pure module can call `t` without
// any setup.

/** The languages the client has, each a table from iOS and one of the web's own. */
export const LOCALES = Object.freeze(['en', 'de', 'es', 'fr', 'it', 'nl', 'pl', 'pt', 'ru', 'uk', 'zh-Hans'])

/** The tables of `web.` keys, by screen, in English only. A browser cannot list a directory. */
export const WEB_TABLES = Object.freeze([
  'web.en.json', 'web.connect.en.json', 'web.place.en.json', 'web.radio.en.json',
  'web.radiosettings.en.json',
])

/**
 * The files of one language in merging order: a later one wins. The iOS table is last, so the
 * web's own only ever fill a gap in it. English carries the `web.` tables, because every other
 * language falls back to it.
 */
export function tableFiles(locale) {
  const own = [`web.weather.${locale}.json`, `${locale}.json`]
  return locale === 'en' ? [...WEB_TABLES, ...own] : own
}

/** One table out of the parsed `tableFiles`, in their order. */
export const mergeTables = (tables) => Object.assign({}, ...tables)

/**
 * What `setStrings` takes for `locale`: its merged table, and the English one. `read` resolves to
 * the parsed file of a name. A file that cannot be read leaves a gap for English to fill, except the
 * English iOS table, which the client cannot do without.
 */
export async function loadTables(locale, read) {
  const load = async (one) => mergeTables(await Promise.all(tableFiles(one).map((name) =>
    (name === 'en.json' ? read(name) : read(name).catch(() => ({}))))))
  const [english, active] = await Promise.all([load('en'), locale === 'en' ? null : load(locale)])
  return [active ?? english, english]
}

let table = null
let fallback = null
let strict = typeof process !== 'undefined' && !!process.versions?.node

/** Installs the active table, and optionally the English one to fall back to. */
export function setStrings(active, english = null) {
  table = active
  fallback = english
}

/** Whether an unknown key throws (tests) or returns the key (production). */
export function setStrict(value) { strict = value }

/** One language's merged table, read from disk. Node only. */
export function readTable(locale) {
  // Synchronous on purpose: `t` is called from pure, synchronous rules.
  const { readFileSync } = process.getBuiltinModule('node:fs')
  return mergeTables(tableFiles(locale).map((name) =>
    JSON.parse(readFileSync(new URL(`../strings/${name}`, import.meta.url), 'utf8'))))
}

/**
 * The string for `key`, with `args` filling its format specifiers in order (`%@`, `%d`, `%lld`,
 * `%.1f`) or by position (`%1$@`). `%%` is a literal percent sign.
 */
export function t(key, ...args) {
  if (table == null && typeof process !== 'undefined' && process.getBuiltinModule) table = readTable('en')
  const template = table?.[key] ?? fallback?.[key]
  if (template == null) {
    if (strict) throw new Error(`l10n: no string for key "${key}"`)
    return key
  }
  return format(template, args)
}

/** True when the active or fallback table holds `key`. */
export function hasString(key) {
  if (table == null && typeof process !== 'undefined' && process.getBuiltinModule) table = readTable('en')
  return table?.[key] != null || fallback?.[key] != null
}

const SPECIFIER = /%(?:(\d+)\$)?(?:\.(\d+))?(@|d|i|u|ld|lld|lu|llu|f|s|%)/g

export function format(template, args) {
  let next = 0
  return template.replace(SPECIFIER, (whole, position, precision, kind) => {
    if (kind === '%') return '%'
    const value = args[position ? Number(position) - 1 : next++]
    if (value == null) return ''
    if (kind === 'f') return Number(value).toFixed(precision ? Number(precision) : 6)
    if (kind === '@' || kind === 's') return String(value)
    return String(Math.trunc(Number(value)))
  })
}
