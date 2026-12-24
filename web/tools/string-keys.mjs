// What the client asks of its string tables, read from the source text of `src/`.
//
// The generator (`strings-to-json.mjs`) keeps a sentence only while something here asks for it,
// and `test/Strings.test.js` checks every one of them against the tables.
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const src = fileURLToPath(new URL('../src/', import.meta.url))

const KEY = /(['"`])((?:weather|web)\.[^'"`\s]*)\1/g
const CALL = /(?<![\w.$])t\(\s*/g

function* files(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) yield* files(path)
    else if (entry.name.endsWith('.js')) yield path
  }
}

/**
 * - `literals`: every quoted `weather.…` or `web.…`, with the files that hold it. A comment
 *   counts: a key too many costs one unused sentence, a key too few a sentence on a screen.
 * - `families`: the fixed part of every key built from a template, `weather.tornadoTag.` of
 *   `weather.tornadoTag.${word}`, with its files. All of its members count as asked for.
 * - `calls`: every `t('key', …)` with the number of arguments after the key, null with a spread.
 * - `unread`: every `t(` whose first argument is neither a literal nor such a template.
 */
export function scanSources(dir = src) {
  const literals = new Map(), families = new Map(), calls = [], unread = []
  const note = (map, key, file) => map.set(key, (map.get(key) ?? new Set()).add(file))
  for (const path of files(dir)) {
    const file = relative(dir, path)
    const text = readFileSync(path, 'utf8')
    for (const [, , key] of text.matchAll(KEY)) {
      if (key.endsWith('.json')) continue                    // the name of a table, in l10n.js
      const cut = key.indexOf('${')
      if (cut === -1) note(literals, key, file)
      else note(families, key.slice(0, cut), file)
    }
    for (const match of text.matchAll(CALL)) {
      const start = match.index + match[0].length
      const [first, ...rest] = argumentsAt(text, start)
      const key = /^(['"`])((?:weather|web)\.[^'"`\s]+)\1$/.exec(first ?? '')?.[2]
      if (key == null) { if (!/^\s*\*|\/\//.test(lineBefore(text, match.index))) unread.push({ file, first }) }
      else if (!key.includes('${')) {
        calls.push({ file, key, count: rest.some((one) => one.startsWith('...')) ? null : rest.length })
      }
    }
  }
  return { literals, families, calls, unread }
}

/** Whether anything in the source can ask for `key`. */
export const isAsked = ({ literals, families }, key) =>
  literals.has(key) || [...families.keys()].some((prefix) => key.startsWith(prefix))

const lineBefore = (text, index) => text.slice(text.lastIndexOf('\n', index - 1) + 1, index)

/** The source text of a call's arguments, from just after its opening bracket. */
function argumentsAt(text, start) {
  const found = []
  let depth = 0, quote = null, from = start
  for (let i = start; i < text.length; i++) {
    const c = text[i]
    if (quote) {
      if (c === '\\') i++
      else if (c === quote) quote = null
    } else if (c === "'" || c === '"' || c === '`') quote = c
    else if ('([{'.includes(c)) depth++
    else if (')]}'.includes(c) && depth > 0) depth--
    else if (c === ')' || (c === ',' && depth === 0)) {
      const one = text.slice(from, i).trim()
      if (one) found.push(one)
      if (c === ')') break
      from = i + 1
    }
  }
  return found
}

/** The specifiers of a sentence, sorted: `%1$@ %2$lld` in any order is the same list. */
export const specifiers = (text) => (text.match(/%(?:\d+\$)?(?:\.\d+)?(?:@|d|i|u|ld|lld|lu|llu|f|s|%)/g) ?? []).sort()

/** How many arguments a sentence needs. */
export function argumentCount(text) {
  let inOrder = 0, highest = 0
  for (const one of specifiers(text)) {
    if (one === '%%') continue
    const position = /^%(\d+)\$/.exec(one)?.[1]
    if (position) highest = Math.max(highest, Number(position))
    else inOrder++
  }
  return Math.max(inOrder, highest)
}
