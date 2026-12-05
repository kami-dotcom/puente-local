import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { LocalLive } from '../web/local-live.js';
import { AudioCapture, wavBlob } from '../web/audio.js';
const wav = () => wavBlob(new Float32Array(6400));

test('streaming audio preserves silence and pads only the last tiny tail', async () => {
  const chunks = [];
  const capture = new AudioCapture({ seconds: .4, rawChunks: true, onChunk: blob => chunks.push(blob), onLevel() {} });
  capture.accept(new Float32Array(6500)); await capture.stop();
  assert.deepEqual(chunks.map(blob => (blob.size - 44) / 2), [6400, 1600]);
});

test('pre-start samples wait, all audio stays ordered and stop runs after draining', async () => {
  const calls = [], results = [];
  const live = new LocalLive({ request: async (path, body, binary, headers) => { calls.push({ path, body, seq: headers['X-Puente-Sequence'] }); return { updates: [], ended: path.endsWith('stop') }; }, onResult: r => results.push(r) });
  live.push(wav(), .4); live.push(wav(), .4); await Promise.resolve(); assert.equal(calls.length, 0);
  await live.start(); await live.finish(); await live.finish();
  assert.deepEqual(calls.map(c => c.path), ['/api/live/start', '/api/live/audio', '/api/live/stop']);
  assert.deepEqual(calls[0].body, { language: 'ru' });
  assert.equal(calls[1].body.size, 44 + 12800 * 2); assert.equal(calls[2].seq, '1'); assert.ok(live.ended);
});

test('English audio retries the identical session, sequence and body before newly queued audio', async () => {
  let failed = false; const sent = []; const errors = []; const starts = [];
  const live = new LocalLive({ language: 'en', request: async (path, body, binary, headers) => {
    if (path.endsWith('start')) starts.push(body);
    if (binary) { sent.push({ body, sequence: headers['X-Puente-Sequence'], session: headers['X-Puente-Session'] }); if (!failed) { failed = true; throw new Error('lost response'); } }
    return { updates: [] };
  }, onResult() {}, onError: e => errors.push(e) });
  await live.start(); live.push(wav(), .4); await live.running;
  assert.ok(live.paused); assert.equal(errors.length, 1);
  live.push(wav(), .4); await live.finish(); await live.retry(); await live.finish();
  assert.deepEqual(starts, [{ language: 'en' }]); assert.equal(live.language, 'en');
  assert.equal(sent[0].sequence, sent[1].sequence); assert.equal(sent[0].body, sent[1].body);
  assert.equal(sent[0].session, sent[1].session);
  assert.equal(sent[2].sequence, '1'); assert.ok(live.ended); assert.equal(live.queue.length, 0);
});

test('a lost English start response can retry with the same language and drain retained audio', async () => {
  const calls = [];
  const live = new LocalLive({ language: 'en', request: async (path, body, binary, headers) => {
    calls.push({ path, body, binary, headers });
    if (calls.length === 1) throw new Error('start response lost');
    return { updates: [] };
  }, onResult() {} });
  live.push(wav(), .4);
  await assert.rejects(live.start(), /start response lost/);
  assert.ok(live.startRequested); assert.equal(live.started, false); assert.equal(live.queue.length, 1);
  assert.throws(() => { live.language = 'ru'; }, TypeError);
  live.paused = true; live.finishing = true;
  await live.retry(); await live.finish();
  assert.deepEqual(calls.map(call => call.path), ['/api/live/start', '/api/live/start', '/api/live/audio', '/api/live/stop']);
  assert.deepEqual(calls[0].body, { language: 'en' }); assert.deepEqual(calls[0].body, calls[1].body);
  assert.deepEqual(calls[0].headers, calls[1].headers);
  assert.deepEqual(calls.map(call => call.headers['X-Puente-Sequence']), ['0', '0', '0', '1']);
  assert.ok(live.ended); assert.equal(live.queue.length, 0);
});

test('a lost final response keeps the English session and stop sequence for retry', async () => {
  const stops = []; let failStop = true;
  const live = new LocalLive({ language: 'en', request: async (path, body, binary, headers) => {
    if (path.endsWith('stop')) { stops.push(headers); if (failStop) { failStop = false; throw new Error('stop response lost'); } }
    return { updates: [] };
  }, onResult() {} });
  await live.start(); live.push(wav(), .4); await live.finish();
  assert.ok(live.paused); assert.equal(live.ended, false);
  await live.retry(); await live.finish();
  assert.deepEqual(stops[0], stops[1]); assert.equal(stops[1]['X-Puente-Sequence'], '1');
  assert.equal(live.language, 'en'); assert.ok(live.ended);
});

test('terminal session errors prevent retrying both start and accepted audio', async () => {
  for (const failedPath of ['/api/live/start', '/api/live/audio']) {
    const calls = [];
    const live = new LocalLive({ language: 'en', request: async path => {
      calls.push(path);
      if (path === failedPath) throw Object.assign(new Error('Inicia una nueva escucha.'), { status: 409 });
      return { updates: [] };
    }, onResult() {} });
    live.push(wav(), .4);
    if (failedPath.endsWith('start')) await assert.rejects(live.start(), { status: 409 });
    else { await live.start(); await live.running; assert.ok(live.paused); }
    assert.equal(live.failureStatus, 409); assert.equal(live.queue.length, 1);
    const previousCalls = [...calls]; await live.retry();
    assert.deepEqual(calls, previousCalls); assert.equal(live.queue.length, 1);
  }
});

test('backlog signals a slow processor while keeping pending audio', async () => {
  let stopSignals = 0;
  const live = new LocalLive({ request: async () => ({}), onResult() {}, onBacklog: () => stopSignals++ });
  for (let i = 0; i < 51; i++) live.push(wav(), .4);
  assert.ok(stopSignals > 0); assert.equal(live.queue.length, 51);
});

// Exercise the browser controller without audio permissions or network access.
async function appHarness() {
  const elements = new Map(), requests = [], downloads = [], copied = [];
  function element() {
    return { value: '', checked: false, children: [], listeners: {}, textContent: '',
      classList: { remove() {}, toggle() {} }, append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; },
      addEventListener(name, callback) { this.listeners[name] = callback; }, click() {}, remove() {} };
  }
  const document = { getElementById(id) { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); },
    createElement: element, body: element(), querySelectorAll: () => [] };
  const context = { document, LocalLive, AudioCapture, Blob, AbortSignal,
    window: { addEventListener() {} }, navigator: { clipboard: { async writeText(text) { copied.push(text); } } },
    setInterval() {}, setTimeout() {},
    URL: { createObjectURL(blob) { downloads.push(blob); return 'blob:export'; }, revokeObjectURL() {} },
    async fetch(path, options) {
      const body = options?.body ? JSON.parse(options.body) : undefined; requests.push({ path, body });
      const result = path === '/api/status' ? { local: { state: 'ready' }, verified: true }
        : path === '/api/suggest' ? { language: body.language, translation: 'Pregunta en español', is_question: true,
          question_es: '¿Por qué?', answers: [{ kind: 'Breve', source: 'Because energy is conserved.', es: 'Porque la energía se conserva.' }] }
        : { translation: 'Traducción al español', language: body.language };
      return { ok: true, async json() { return result; } };
    } };
  const source = await readFile(new URL('../web/local-app.js', import.meta.url), 'utf8');
  runInNewContext(source.replace(/^import .*;\r?\n/gm, '') + '\nglobalThis.app = { state, controls, createEntry, translateText, suggest, status, liveErrorMessage };', context);
  await context.app.status();
  return { ...context.app, elements, requests, downloads, copied, context };
}

test('changing source keeps existing row languages and exports a mixed session accurately', async () => {
  const app = await appHarness();
  await app.translateText('Русский вопрос');
  const selector = app.elements.get('source-language'); selector.value = 'en'; selector.listeners.change();
  assert.equal(app.state.entries[0].language, 'ru'); assert.equal(app.state.entries[0].original.lang, 'ru');
  assert.equal(app.elements.get('manual-text').lang, 'en'); assert.match(app.elements.get('sample').textContent, /inglés/);
  await app.translateText('An English question');
  assert.deepEqual(app.requests.filter(r => r.path === '/api/translate').map(r => r.body.language), ['ru', 'en']);
  assert.equal(app.state.entries[1].original.lang, 'en'); assert.match(app.elements.get('source-column-label').textContent, /RU \/ EN/);
  app.elements.get('export').listeners.click(); const exported = await app.downloads[0].text();
  assert.match(exported, /Ruso: Русский вопрос/); assert.match(exported, /Inglés: An English question/);
});

test('source changes are blocked throughout capture, preparation, manual work and pending audio', async () => {
  const app = await appHarness(); const selector = app.elements.get('source-language');
  for (const flag of ['starting', 'recording', 'stopping', 'manual']) {
    app.state[flag] = true; app.controls(); assert.equal(selector.disabled, true, flag);
    selector.value = 'en'; selector.listeners.change(); assert.equal(app.state.language, 'ru', flag); assert.equal(selector.value, 'ru', flag);
    app.state[flag] = false;
  }
  app.state.live = { ended: false, paused: true }; app.controls(); assert.equal(selector.disabled, true);
  selector.value = 'en'; selector.listeners.change(); assert.equal(app.state.language, 'ru');
  app.state.live.ended = true; app.controls(); assert.equal(selector.disabled, false);
  selector.value = 'en'; selector.listeners.change(); assert.equal(app.state.language, 'en');
});

test('terminal session errors offer a new session while preserving export and clear', async () => {
  const app = await appHarness(); await app.translateText('Keep this text');
  app.state.live = { ended: false, paused: true, failureStatus: 409 }; app.controls();
  assert.equal(app.elements.get('retry').disabled, true);
  assert.equal(app.elements.get('clear').disabled, false); assert.equal(app.elements.get('export').disabled, false);
  assert.match(app.elements.get('pending-label').textContent, /Nueva sesión/);
  assert.match(app.elements.get('session-state').textContent, /Nueva sesión/);
  const message = app.liveErrorMessage({ message: 'La sesión ya no está disponible.', status: 409 });
  assert.match(message, /Nueva sesión/); assert.doesNotMatch(message, /Puedes reintentar/);
  app.elements.get('export').listeners.click(); assert.match(await app.downloads[0].text(), /Keep this text/);
});

test('suggestions use the entry language and same-language history after the selector changes', async () => {
  const app = await appHarness();
  for (const [text, language] of [['Old English', 'en'], ['Русский один', 'ru'], ['Recent English', 'en'], ['Русский два', 'ru']]) app.createEntry(text, false, language);
  const entry = app.createEntry('Why does energy change?', false, 'en'); entry.result = { translation: '¿Por qué cambia la energía?' };
  app.state.suggestions.push({ entry, topic: 'Physics', generation: app.state.generation });
  await app.suggest();
  const sent = app.requests.find(r => r.path === '/api/suggest').body;
  assert.equal(app.state.language, 'ru'); assert.equal(sent.language, 'en');
  assert.deepEqual(sent.history, ['Old English', 'Recent English']);
  const card = app.elements.get('answers').children.find(child => child.className === 'answer-card');
  assert.equal(card.children[1].lang, 'en'); assert.match(card.children[3].textContent, /inglés/);
  await card.children[3].listeners.click(); assert.deepEqual(app.copied, ['Because energy is conserved.']);
  app.elements.get('export').listeners.click(); assert.match(await app.downloads[0].text(), /Inglés: Because energy is conserved\./);
});
