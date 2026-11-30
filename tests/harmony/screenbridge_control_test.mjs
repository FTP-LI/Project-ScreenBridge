import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CONTROL_MAGIC, CONTROL_VERSION, crc32, FrameDecoder, encodeFrame, encodeControl, decodeControl } from '../../apps/harmony/screenbridge/entry/src/main/ets/protocol.ts';

test('formal tablet protocol encodes and decodes SBC1 ready', () => {
  const payload = encodeControl('ready', CONTROL_VERSION, true, true);
  assert.deepEqual(Array.from(payload), [83, 66, 67, 49, 2, 1, 0, 3]);
  assert.equal(new TextDecoder().decode(payload.subarray(0, 4)), CONTROL_MAGIC);
  assert.deepEqual(decodeControl(payload), {
    kind: 'ready', version: 1, paired: true, accept: true
  });
});

test('formal tablet protocol rejects malformed control flags', () => {
  const bad = encodeControl('stop', 1, false, false);
  bad[7] = 0x80;
  assert.throws(() => decodeControl(bad));
});

test('checksums match the Windows sender for a maximum-sized payload', () => {
  const bytes = Uint8Array.from({ length: 65536 }, (_, i) => (i * 53) % 251);
  assert.equal(crc32(bytes), 0xa47ca735);
  assert.equal(crc32(bytes.subarray(0, 0)), 0);
});

test('compacts fragmented full payloads and retains previously returned frames', () => {
  const frames = [31001, 65536, 0, 42123].map((size, i) =>
    encodeFrame(i, Uint8Array.from({length: size}, (_, j) => (j * 17 + i) & 255)));
  const stream = Buffer.concat(frames);
  const decoder = new FrameDecoder();
  const decoded = [];
  for (let start = 0; start < stream.length; start += 8191) {
    decoder.push(stream.subarray(start, start + 8191));
    let frame;
    while ((frame = decoder.take()) !== undefined) decoded.push(Buffer.from(frame));
  }
  assert.deepEqual(decoded, frames.map(f => Buffer.from(f)));
});
