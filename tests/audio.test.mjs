import { test } from 'node:test';
import assert from 'node:assert/strict';
import { wavBlob, AudioCapture, SpeechSegmenter, mergeWavBlobs } from '../web/audio.js';
import { RequestPacer } from '../web/pacing.js';

test('WAV is mono PCM 16 kHz and clips to signed 16-bit', async () => {
  const buffer = await wavBlob(new Float32Array([-2, -1, 0, 1, 2])).arrayBuffer();
  const view = new DataView(buffer);
  assert.equal(buffer.byteLength, 54);
  assert.equal(view.getUint32(24, true), 16000);
  assert.equal(view.getUint16(22, true), 1);
  assert.equal(view.getUint32(40, true), 10);
  assert.equal(view.getInt16(44, true), -32768);
  assert.equal(view.getInt16(48, true), 0);
  assert.equal(view.getInt16(52, true), 32767);
});

test('chunks preserve all samples across boundaries and flush final tail', async () => {
  const chunks = [];
  const capture = new AudioCapture({ seconds: 1, onChunk: blob => chunks.push(blob), onLevel() {} });
  for (let i = 0; i < 35; i++) capture.accept(new Float32Array(1024).fill(.1));
  capture.flushChunk();
  assert.equal(chunks.length, 3);
  assert.equal(chunks.reduce((n, blob) => n + (blob.size - 44) / 2, 0), 35 * 1024);
});

test('silent chunks never reach the provider', () => {
  let calls = 0;
  const capture = new AudioCapture({ seconds: 1, onChunk() { calls++; }, onLevel() {} });
  capture.accept(new Float32Array(32000)); capture.flushChunk();
  assert.equal(calls, 0);
});

test('canceling a permission wait releases any stream that arrives later', async () => {
  const capture = new AudioCapture({ seconds: 1, onChunk() {}, onLevel() {} });
  let resolvePermission;
  let stopped = 0;
  const pending = capture.permission(new Promise(resolve => { resolvePermission = resolve; }));
  const rejected = assert.rejects(pending, /cancelada/);
  await capture.stop(false);
  await rejected;
  resolvePermission({ getTracks: () => [{ stop() { stopped++; } }] });
  await Promise.resolve();
  assert.equal(stopped, 1);
});

const audio = (seconds, level = 0) => new Float32Array(Math.round(seconds * 16000)).fill(level);

test('automatic capture emits at a pause and keeps listening for the next phrase', () => {
  const chunks = [], activity = [];
  const capture = new AudioCapture({ onChunk: (blob, seconds) => chunks.push({ blob, seconds }), onLevel() {}, onActivity: value => activity.push(value) });
  capture.accept(audio(4)); // Waiting does not send silent files.
  capture.accept(audio(1.2, .08));
  capture.accept(audio(.4));
  assert.equal(chunks.length, 0); // A short breath doesn't cut the sentence.
  capture.accept(audio(.3));
  assert.equal(chunks.length, 1);
  assert.ok(chunks[0].seconds < 2.1);
  capture.accept(audio(10));
  capture.accept(audio(.8, .05));
  capture.accept(audio(.7));
  assert.equal(chunks.length, 2);
  assert.deepEqual(activity, [true, false, true, false]);
  assert.ok(!capture.stopping);
});

test('continuous speech has bounded latency and no lost or repeated voice samples', async () => {
  const chunks = [];
  const segmenter = new SpeechSegmenter({ onChunk: (blob, seconds) => chunks.push({ blob, seconds }) });
  const input = audio(17.33, .05);
  for (let offset = 0; offset < input.length; offset += 1024) segmenter.accept(input.subarray(offset, offset + 1024));
  segmenter.finish(true);
  assert.equal(chunks.length, 3);
  assert.ok(chunks.every(chunk => chunk.seconds <= 6));
  assert.equal(chunks.reduce((sum, chunk) => sum + (chunk.blob.size - 44) / 2, 0), input.length);
});

test('silence, quiet background and a brief click do not cause transcriptions', () => {
  let count = 0;
  const segmenter = new SpeechSegmenter({ onChunk() { count++; } });
  segmenter.accept(audio(15)); segmenter.accept(audio(15, .001));
  segmenter.accept(audio(.04, .9)); segmenter.accept(audio(2));
  segmenter.finish(true);
  assert.equal(count, 0);
});

test('a short spoken answer survives pause detection with its lead-in', async () => {
  const chunks = [];
  const segmenter = new SpeechSegmenter({ onChunk: blob => chunks.push(blob) });
  segmenter.accept(audio(.5, .001));
  segmenter.accept(audio(.18, .05)); segmenter.accept(audio(1));
  assert.equal(chunks.length, 1);
  const wav = new DataView(await chunks[0].arrayBuffer());
  assert.equal(wav.getInt16(44, true), 32); // Quiet lead-in was preserved.
});

test('stopping flushes the last phrase once; canceling discards it', async () => {
  for (const flush of [true, false]) {
    const chunks = [];
    const capture = new AudioCapture({ onChunk: blob => chunks.push(blob), onLevel() {} });
    capture.accept(audio(.753, .05));
    await capture.stop(flush); await capture.stop(flush);
    assert.equal(chunks.length, flush ? 1 : 0);
    if (flush) assert.equal((chunks[0].size - 44) / 2, 12048);
  }
});

test('pending WAVs combine in order with correct lengths and no duplicated samples', async () => {
  const first = wavBlob(audio(.5, .1)), second = wavBlob(audio(.75, -.1));
  const combined = await mergeWavBlobs([first, second]);
  const view = new DataView(await combined.arrayBuffer());
  assert.equal(combined.size, 44 + 20000 * 2);
  assert.equal(view.getUint32(4, true), combined.size - 8);
  assert.equal(view.getUint32(40, true), combined.size - 44);
  assert.equal(view.getInt16(44 + 7999 * 2, true), 3276);
  assert.equal(view.getInt16(44 + 8000 * 2, true), -3276);
});

test('request pacing allows the first phrase immediately and spaces rapid phrases', async () => {
  let now = 10000;
  const sleeps = [];
  const pacer = new RequestPacer({ now: () => now, sleep: async ms => { sleeps.push(ms); now += ms; } });
  await pacer.wait('audio'); await pacer.wait('text');
  assert.deepEqual(sleeps, []);
  await pacer.wait('audio');
  assert.deepEqual(sleeps, [3200]);
  await pacer.wait('text');
  assert.deepEqual(sleeps, [3200, 2800]);
});
