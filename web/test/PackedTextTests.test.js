// Packed text (spec §8.1): the code table, the decoder on the bot's own chunks, and what damaged
// bytes do to it. `fixtures/packed_text_replies.json` holds whole replies the bot's encoder made
// from products the dish received, each chunk with the words the bot's own decoder reads.

import { before, describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

import {
  MeshWXDecodeError, MeshWXPackedText, MeshWXTables, MeshWXTextTable, MeshWXWire, decode, encode, hexToBytes,
} from '../src/meshwx/index.js';
import { defaultBundleDirectory, nodeBundleLoader } from '../src/meshwx/nodeLoader.js';
import { WeatherTrafficSummary } from '../src/screen/WeatherTrafficSummary.js';
import { objectLoader, sharedTables, vector } from './helpers/meshwx-vectors.js';

const replies = JSON.parse(await readFile(
  new URL('./fixtures/packed_text_replies.json', import.meta.url), 'utf8',
));
const chunks = replies.flat();

/** What a damaged chunk may do: refuse, or read as some text no longer than its bits allow. */
function readsOrRefuses(bytes) {
  try {
    const { text } = decode(bytes);
    // The shortest code is five bits and the longest token 24 characters.
    assert.ok(text.length <= Math.ceil((bytes.length * 8) / 5) * MeshWXWire.maxPackedTokenBytes);
  } catch (error) {
    assert.ok(error instanceof MeshWXDecodeError, String(error));
  }
}

describe('Packed text', () => {
  let file;
  let protocol;
  before(async () => {
    await sharedTables();
    file = await nodeBundleLoader()('text_table_1.json');
    protocol = await nodeBundleLoader()('protocol.json');
  });

  test('the shipped table is the file protocol.json names', async () => {
    const [entry] = protocol.v5.packed_text.tables;
    const directory = process.env.MESHWX_CLIENT_DATA ?? fileURLToPath(defaultBundleDirectory);
    const bytes = await readFile(`${directory}/${entry.file}`);
    assert.equal(bytes.length, entry.bytes);
    assert.equal(createHash('sha256').update(bytes).digest('hex'), entry.sha256);
    assert.equal(await MeshWXTextTable.isPublished(JSON.parse(bytes), entry), true);
    assert.deepStrictEqual(
      protocol.v5.packed_text.tables.map((one) => one.table), MeshWXTables.textTableNumbers,
    );
    assert.equal(new MeshWXTextTable(file).tokens.length, entry.symbols);
  });

  test('a table that is missing, altered or not listed is not held', async () => {
    const held = async (files) => (await MeshWXTables.from(objectLoader(files))).readsPackedText;
    assert.equal(await held({ protocol, text_table_1: file }), true);
    assert.equal(await held({ protocol }), false);
    assert.equal(await held({ text_table_1: file }), false);
    const tokens = [...file.tokens];
    [tokens[0], tokens[1]] = [tokens[1], tokens[0]];
    assert.equal(await held({ protocol, text_table_1: { ...file, tokens } }), false);
  });

  test('a file that is no table is refused, not guessed at', () => {
    const good = { table: 1, escape: 2, pad: 5, bits: [2, 2, 3, 3, 3, 3], tokens: [' ', 'rain', '', 'S', 'now', ''] };
    assert.equal(new MeshWXTextTable(good).number, 1);
    for (const wrong of [
      { table: 0 }, { pad: 4 }, { escape: 1 }, { bits: [2, 2, 3, 3, 3] }, { bits: [2, 2, 3, 3, 3, 4] },
      { bits: [3, 2, 3, 3, 3, 3] }, { bits: [2, 2, 2, 3, 3, 3] }, { tokens: [' ', 'rain', '', 'é', 'now', ''] },
      { tokens: [' ', 'x'.repeat(25), '', 'S', 'now', ''] },
    ]) assert.throws(() => new MeshWXTextTable({ ...good, ...wrong }), RangeError, JSON.stringify(wrong));
  });

  test("the spec's small example", () => {
    const table = new MeshWXTextTable({
      table: 9, escape: 2, pad: 5, bits: [2, 2, 3, 3, 3, 3], tokens: [' ', 'rain', '', 'S', 'now', ''],
    });
    const text = (...body) => new TextDecoder().decode(table.decode(Uint8Array.from(body)));
    assert.equal(text(0xb8, 0x7f), 'Snow rain');
    assert.equal(text(0x98, 0x52, 0xc3), '°');
    assert.equal(text(), '');
    assert.equal(table.decode(Uint8Array.from([0x98])), null, 'ends inside an escaped byte');
  });

  test('every real chunk decodes alone to what the bot reads', () => {
    assert.ok(chunks.length > 50 && replies.some((reply) => reply.length === 4));
    for (const { hex, text } of chunks) assert.equal(decode(hexToBytes(hex)).text, text);
  });

  test('a chunk cut short or with a bit flipped reads or is refused, and never more', () => {
    for (const { hex } of chunks) {
      const bytes = hexToBytes(hex);
      for (let length = 0; length <= bytes.length; length += 1) readsOrRefuses(bytes.subarray(0, length));
      for (let bit = MeshWXWire.packedTextFixedSize * 8; bit < bytes.length * 8; bit += 1) {
        const damaged = Uint8Array.from(bytes);
        damaged[bit >> 3] ^= 0x80 >> (bit & 7);
        readsOrRefuses(damaged);
      }
    }
  });

  test('a chunk is refused short, inside an escaped byte, or when it is not UTF-8', () => {
    const kind = (bytes) => {
      try { decode(bytes); } catch (error) { return error.kind; }
      return null;
    };
    const head = [1, 0x7a, 0x4c, 0xd0, 1, 1, 0, 1, 1, 0, 0];
    assert.equal(kind(Uint8Array.from(head)), 'truncated');
    assert.equal(decode(Uint8Array.from([...head, 0])).text, '', 'an empty body is the empty text');
    // ESCAPE's own code, most significant bit first, then the byte.
    let code = 0;
    for (let index = 1; index <= file.escape; index += 1) code = (code + 1) << (file.bits[index] - file.bits[index - 1]);
    const width = file.bits[file.escape];
    const body = (byte, bits) => {
      const all = code.toString(2).padStart(width, '0') + byte.toString(2).padStart(8, '0');
      return all.slice(0, bits).padEnd(Math.ceil(bits / 8) * 8, '1').match(/.{8}/g).map((one) => parseInt(one, 2));
    };
    assert.equal(kind(Uint8Array.from([...head, 0, ...body(0x41, width + 8)])), null);
    assert.equal(kind(Uint8Array.from([...head, 0, ...body(0xc2, width + 8)])), 'badUTF8');
    assert.equal(kind(Uint8Array.from([...head, 0, ...body(0xc2, 16)])), 'packedTextTruncated');
  });

  test('an unknown table leaves the words out and the rest in', () => {
    const bytes = hexToBytes(vector('packed_text_afd_cut_chunk1').hex);
    bytes[8] = 77;
    const message = decode(bytes);
    assert.deepStrictEqual(message, { ...vector('packed_text_afd_cut_chunk1').decoded, table: 77, text: null });
    assert.equal(MeshWXPackedText.isReadableChunk(message), false);
    // A client whose bundle has no table at all.
    const known = hexToBytes(vector('packed_text_metar').hex);
    assert.equal(decode(known, { tables: new MeshWXTables({}) }).text, null);
    assert.throws(() => encode(message), 'a client never writes one');
  });

  test('the traffic screen names it as the text reply it is', () => {
    const entry = { dataType: MeshWXWire.dataType, hex: vector('packed_text_afd_cut_chunk1').hex };
    const packed = WeatherTrafficSummary.make({ entry });
    const { subject, idx, total, cut } = vector('packed_text_afd_cut_chunk1').decoded;
    assert.deepStrictEqual(packed, WeatherTrafficSummary.describe({ name: 'text', subject, idx, total, cut }, { entry }));
  });
});
