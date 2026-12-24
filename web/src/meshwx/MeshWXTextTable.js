// One code table of Packed text (spec §8.1, §16.4): the bundle's `text_table_<n>.json`, read into
// what a decoder needs.
//
// The file lists every symbol in code order with its code length, so the codes follow from the
// positions alone and nothing here sorts or compares strings. A decoder that differs from the
// bot's by one symbol does not fail, it shows readable nonsense: hence the checks on the shape
// here, and the check of the file's SHA-256 where it is loaded (`MeshWXTables.from`).

import { MeshWXWire } from './MeshWXWire.js';

const ASCII = /^[\n\x20-\x7e]+$/;

export class MeshWXTextTable {
  /** From the parsed table file. Throws a `RangeError` for one that is not a usable table. */
  constructor({ table, escape, pad, bits, tokens }) {
    const width = MeshWXWire.maxPackedCodeBits;
    const count = bits?.length ?? 0;
    if (!Number.isInteger(table) || table < 1 || table > 255) throw new RangeError('text table: bad number');
    if (count < 2 || tokens?.length !== count) throw new RangeError('text table: bad lengths');
    if (pad !== count - 1 || !(escape >= 0 && escape < pad) || tokens[escape] !== '' || tokens[pad] !== '') {
      throw new RangeError('text table: bad controls');
    }
    /** The table's number, the `table` byte of a chunk. */
    this.number = table;
    this.escape = escape;
    this.pad = pad;
    this.tokens = tokens;
    // For each code length: its first code, the position of that code's symbol, and how many.
    this._first = new Array(width + 1).fill(0);
    this._position = new Array(width + 1).fill(0);
    this._count = new Array(width + 1).fill(0);
    let code = 0;
    let previous = bits[0];
    for (let index = 0; index < count; index += 1) {
      const length = bits[index];
      if (!Number.isInteger(length) || length < Math.max(1, previous) || length > width) {
        throw new RangeError('text table: code lengths out of order or range');
      }
      const token = tokens[index];
      if (index !== escape && index !== pad
        && !(typeof token === 'string' && token.length <= MeshWXWire.maxPackedTokenBytes && ASCII.test(token))) {
        throw new RangeError('text table: bad token');
      }
      code *= 2 ** (length - previous);
      previous = length;
      if (this._count[length] === 0) {
        this._first[length] = code;
        this._position[length] = index;
      }
      this._count[length] += 1;
      code += 1;
    }
    // The codes must fill the code space, or PAD would not be all ones and a run of bits could be
    // no code at all.
    if (code !== 2 ** previous) throw new RangeError('text table: the codes do not fill the code space');
  }

  /**
   * The UTF-8 bytes one chunk's codes stand for, read from `offset` to the end of `bytes`, or null
   * when the packet ends inside the byte an ESCAPE announces. Ending inside a code, or at PAD, is
   * the normal end: what is left is padding.
   */
  decode(bytes, offset = 0) {
    const out = [];
    let value = 0;
    let length = 0;
    /** Bits still to read of an escaped byte; 0 while reading codes. */
    let escaped = 0;
    for (let position = offset * 8; position < bytes.length * 8; position += 1) {
      value = (value << 1) | ((bytes[position >> 3] >> (7 - (position & 7))) & 1);
      if (escaped > 0) {
        escaped -= 1;
        if (escaped === 0) {
          out.push(value);
          value = 0;
        }
        continue;
      }
      length += 1;
      const at = value - this._first[length];
      if (at < 0 || at >= this._count[length]) continue;
      const symbol = this._position[length] + at;
      value = 0;
      length = 0;
      if (symbol === this.pad) return Uint8Array.from(out);
      if (symbol === this.escape) {
        escaped = 8;
        continue;
      }
      const token = this.tokens[symbol];
      for (let index = 0; index < token.length; index += 1) out.push(token.charCodeAt(index));
    }
    return escaped > 0 ? null : Uint8Array.from(out);
  }

  /**
   * Whether a parsed table file is the published one, by the SHA-256 `protocol.json` lists.
   *
   * The sum is of the file's bytes and a loader hands over parsed JSON (PORTING §8), so the file is
   * written out again the way it is published: compact, in its own key order, ending in a newline.
   * That also holds in the single-file build, which carries the table with every `<` escaped.
   */
  static async isPublished(file, { sha256 }) {
    try {
      const bytes = new TextEncoder().encode(`${JSON.stringify(file)}\n`);
      const digest = new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256', bytes));
      return [...digest].map((byte) => byte.toString(16).padStart(2, '0')).join('') === sha256;
    } catch {
      return false;
    }
  }
}
