import { AudioCapture } from './audio.js';
import { LocalLive } from './local-live.js';
const $ = id => document.getElementById(id);
const state = { ready: false, verified: false, recording: false, starting: false, stopping: false,
  busy: false, manual: false, entries: [], capture: null, live: null, elapsed: 0, startedAt: 0,
  rows: new Map(), suggestions: [], suggesting: false, generation: 0, language: 'ru' };
const languages = {
  ru: { name: 'Ruso', sample: 'Сегодня мы изучаем закон сохранения энергии. Почему энергия не исчезает, а превращается из одной формы в другую?' },
  en: { name: 'Inglés', sample: 'Today we are studying the law of conservation of energy. Why does energy change from one form to another instead of disappearing?' }
};
function languageLocked() { return state.recording || state.starting || state.stopping || state.manual || Boolean(state.live && !state.live.ended); }
function updateLanguageUI() {
  const name = languages[state.language].name.toLocaleLowerCase('es');
  $('source-language').value = state.language; $('source-language-code').textContent = state.language.toUpperCase();
  $('language-heading').textContent = `Tu clase en ${name}, con claridad en español.`;
  $('language-description').textContent = `Escucha en ${name}. Comprende en español. Encuentra las palabras para responder.`;
  $('sample').textContent = `Probar con una frase en ${name} →`;
  $('manual-summary').textContent = `Introducir o corregir texto en ${name}`; $('manual-label').textContent = `Texto en ${name}`;
  $('manual-text').placeholder = `Escribe aquí una frase en ${name}…`; $('manual-text').lang = state.language;
  const hint = $('answers-language-hint');
  if (hint) hint.textContent = `Conecta Groq y activa las sugerencias si quieres ayuda para responder en ${name} y español.`;
  const sources = [...new Set([...state.entries.map(entry => entry.language), state.language])];
  $('source-column-label').textContent = `${sources.join(' / ').toUpperCase()} · TRANSCRIPCIÓN ORIGINAL`;
}
function answerText(answer, language) { return answer.source ?? answer[language] ?? ''; }
function node(tag, className, text) {
  const el = document.createElement(tag); if (className) el.className = className;
  if (text !== undefined) el.textContent = text; return el;
}
function notify(message, success = false) {
  $('notice').textContent = message; $('notice').className = success ? 'notice success' : 'notice'; $('notice').hidden = !message;
}
function liveErrorMessage(error) {
  return `${error.message} ${error.status === 409 ? 'Pulsa «Nueva sesión» para volver a escuchar. El texto sigue disponible para exportar.' : 'Puedes reintentar el audio pendiente o empezar una nueva sesión.'}`;
}
function controls() {
  const unfinished = state.live && !state.live.ended;
  const terminal = state.live?.failureStatus === 409;
  $('start').disabled = state.stopping || state.manual || (!state.recording && !state.starting && (!state.ready || unfinished));
  $('start').textContent = state.recording ? '■   Detener escucha' : state.starting ? 'Cancelar preparación' : '●   Empezar a escuchar';
  for (const id of ['source-language', 'source', 'interval', 'sample', 'translate-text']) $(id).disabled = languageLocked();
  $('clear').disabled = state.recording || state.starting || state.stopping || state.manual || state.busy;
  $('export').disabled = !state.entries.length; $('retry').disabled = state.busy || state.stopping || terminal;
  $('pending-bar').hidden = !state.live?.paused;
  $('pending-label').textContent = terminal ? 'La escucha no puede continuar. Exporta el texto y pulsa «Nueva sesión».' : 'La escucha se detuvo. El audio pendiente sigue en esta ventana.';
  $('recording-dot').className = state.recording ? 'dot recording' : 'dot';
  $('session-state').textContent = !state.ready ? 'Preparando modelos locales…' : state.recording ? 'Escucha local activa' : state.stopping ? 'Terminando la última frase…' : terminal ? 'Escucha interrumpida · Nueva sesión' : state.live?.paused ? 'Audio pendiente de reintento' : state.entries.length ? 'Escucha detenida' : 'Listo para escuchar sin conexión';
}
function updateUsage(usage) {
  if (!usage) return;
  $('usage-audio').textContent = `${(usage.audio_seconds / 60).toFixed(1)} min`;
  $('usage-requests').textContent = usage.text_requests.toLocaleString('es'); $('usage-tokens').textContent = usage.tokens.toLocaleString('es');
}
async function request(path, data = {}, blob = false, headers = {}) {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': blob ? 'audio/wav' : 'application/json', 'X-Puente-Client': '1', ...headers },
    body: blob ? data : JSON.stringify(data), signal: AbortSignal.timeout(45000) });
  const result = await response.json(); updateUsage(result.usage);
  if (!response.ok) { const error = new Error(result.error || 'No se pudo completar la solicitud.'); error.status = response.status; throw error; }
  return result;
}
async function status() {
  try {
    const response = await fetch('/api/status', { signal: AbortSignal.timeout(5000) }); if (!response.ok) throw new Error();
    const result = await response.json(); state.ready = result.local?.state === 'ready'; state.verified = result.verified;
    $('connection-label').textContent = state.ready ? 'Local listo · sin conexión' : result.local?.state === 'error' ? 'Revisar modelos' : 'Cargando modelos…';
    $('connection-top').classList.toggle('connected', state.ready); $('connection-dot').classList.toggle('teal', state.verified);
    $('ai-status').textContent = state.verified ? 'Groq conectado para sugerencias' : 'Groq opcional · sin conectar';
    if (result.local?.error) notify(result.local.error); updateUsage(result.usage); controls(); return result.local?.state;
  } catch { state.ready = false; notify('No se pudo contactar con Puente. Mantén abierta la aplicación.'); controls(); return 'unavailable'; }
}
function openConnection() { $('connection-dialog').showModal(); status(); }
function createEntry(text, sample = false, language = state.language) {
  $('empty-state').hidden = true;
  const entry = { text, language, at: new Date().toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit' }), final: false, result: null, row: node('article', 'transcript-row') };
  entry.meta = node('div', 'row-meta'); entry.tag = node('span', 'question-tag', sample ? 'PRUEBA LOCAL' : 'PROVISIONAL'); entry.meta.append(node('span', '', entry.at), node('span', 'row-language', languages[language].name), entry.tag);
  entry.original = node('p', 'original', text); entry.original.lang = language; entry.translation = node('p', 'translated translation-wait', 'Traduciendo…'); entry.translation.lang = 'es';
  const content = node('div', 'row-text'); content.append(entry.original, entry.translation); entry.row.append(entry.meta, content);
  $('conversation').append(entry.row); state.entries.push(entry); updateLanguageUI();
  $('fragment-count').textContent = `${state.entries.length} ${state.entries.length === 1 ? 'fragmento' : 'fragmentos'}`; return entry;
}
function updateEntry(entry, update) {
  entry.text = update.text; entry.original.textContent = update.text; entry.translation.textContent = update.translation;
  entry.translation.classList.remove('translation-wait'); entry.result = { ...entry.result, translation: update.translation, language: entry.language };
  const becameFinal = update.final && !entry.final; entry.final = update.final;
  entry.tag.textContent = update.final ? 'FRASE COMPLETA' : 'PROVISIONAL'; if (becameFinal) enqueueSuggestion(entry);
}
function liveResult(result, language) {
  const view = $('conversation'); const follow = view.scrollHeight - view.scrollTop - view.clientHeight < 100;
  for (const update of result.updates || []) {
    let entry = state.rows.get(update.id); if (!entry) { entry = createEntry(update.text, false, language); state.rows.set(update.id, entry); } updateEntry(entry, update);
  }
  if (follow) view.scrollTop = view.scrollHeight; controls();
}
function showAnswers(entry) {
  const target = $('answers'); target.replaceChildren(); const block = node('div', 'question-block');
  block.append(node('span', 'question-tag', `PREGUNTA · ${entry.at} · ${languages[entry.language].name}`), node('p', '', entry.result.question_es)); target.append(block);
  if (entry.result.needs_context) target.append(node('p', 'context-warning', 'Faltan datos para responder con certeza. Estas opciones piden aclaración.'));
  for (const answer of entry.result.answers || []) {
    const text = answerText(answer, entry.language); const card = node('div', 'answer-card'); const original = node('p', 'answer-source', text); original.lang = entry.language;
    const spanish = node('p', 'answer-es', answer.es); spanish.lang = 'es';
    const copy = node('button', '', `Copiar respuesta en ${languages[entry.language].name.toLocaleLowerCase('es')} ↗`);
    copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(text); copy.textContent = 'Copiada ✓'; } catch { notify('Selecciona la respuesta para copiarla.'); } });
    card.append(node('span', 'answer-kind', answer.kind), original, spanish, copy); target.append(card);
  }
  if (!entry.result.answers?.length) target.append(node('p', 'context-warning', 'No se generó una sugerencia para esta pregunta.'));
}
function enqueueSuggestion(entry) {
  if (!$('enable-ai').checked || !state.verified) return;
  if (state.suggestions.length >= 3) { $('enable-ai').checked = false; notify('Las sugerencias van con retraso y se han pausado. La traducción local continúa.'); return; }
  state.suggestions.push({ entry, topic: $('topic').value, generation: state.generation }); suggest();
}
async function suggest() {
  if (state.suggesting) return; state.suggesting = true;
  while (state.suggestions.length) {
    const item = state.suggestions.shift();
    try {
      const index = state.entries.indexOf(item.entry); const history = state.entries.slice(0, index).filter(entry => entry.language === item.entry.language).slice(-3).map(entry => entry.text);
      const result = await request('/api/suggest', { text: item.entry.text, topic: item.topic, history, language: item.entry.language });
      if (item.generation === state.generation) { item.entry.result = { ...result, translation: item.entry.result.translation, language: item.entry.language }; if (result.is_question) showAnswers(item.entry); }
      if (state.suggestions.length) await new Promise(resolve => setTimeout(resolve, 6000));
    } catch (error) { if (item.generation === state.generation) { state.suggestions = []; $('enable-ai').checked = false; notify(`Sugerencias pausadas: ${error.message} La traducción local sigue disponible.`); } }
  }
  state.suggesting = false;
}
async function startCapture() {
  if (state.starting) { await state.capture?.stop(false); return; }
  if (state.recording) return stopCapture();
  if (!state.ready || state.stopping || state.manual || (state.live && !state.live.ended)) return;
  const language = state.language;
  state.starting = true; state.rows = new Map(); notify(''); controls();
  const live = new LocalLive({ request, language, onResult: result => liveResult(result, language), onBusy: busy => { state.busy = busy; controls(); },
    onBacklog: () => { notify('El equipo va con retraso. Se detuvo la captura para terminar el audio pendiente.'); void stopCapture(); },
    onError: error => { notify(liveErrorMessage(error)); void stopCapture(); controls(); } });
  state.live = live;
  const capture = new AudioCapture({ seconds: .4, rawChunks: true,
    onChunk: (blob, seconds) => live.push(blob, seconds), onLevel: level => { $('level').value = level; },
    onEnded: () => { notify('Se terminó de compartir el audio.'); void stopCapture(); } });
  state.capture = capture;
  try {
    // Keep the permission chooser within the browser's user gesture. Audio waits
    // in the queue until the server acknowledges the stream session.
    await capture.start($('source').value); if (capture.stopping) throw new Error('Preparación cancelada.');
    await live.start();
    if (capture.stopping) { await live.finish(); throw new Error('Preparación cancelada.'); }
    state.recording = true; state.startedAt = Date.now();
    notify('Escucha automática local activada. Los subtítulos provisionales se corrigen mientras hablas; la escucha continúa hasta Detener.', true);
  } catch (error) {
    await capture.stop(false); state.capture = null;
    if (live.startRequested && !live.ended) {
      // The server may have accepted start even when its response was lost.
      // Keep the session, language and queued audio available to retry or cancel.
      live.paused = true; live.finishing = true;
      notify(liveErrorMessage(error));
    } else { state.live = null; notify(error.message); }
  }
  finally { state.starting = false; controls(); }
}
async function stopCapture() {
  if (state.stopping) return; state.stopping = true;
  if (state.recording) state.elapsed += Date.now() - state.startedAt; state.recording = false; controls();
  await state.capture?.stop(); state.capture = null; await state.live?.finish(); state.stopping = false; controls();
}
async function translateText(text, sample = false) {
  if (!state.ready || languageLocked()) return; const language = state.language; state.manual = true; controls(); const entry = createEntry(text, sample, language);
  try { const result = await request('/api/translate', { text, language }); updateEntry(entry, { text, translation: result.translation, final: true }); }
  catch (error) { entry.translation.textContent = 'No se pudo traducir. El texto permanece para copiarlo y reintentar.'; notify(error.message); }
  finally { state.manual = false; controls(); }
}
$('start').addEventListener('click', startCapture);
$('source-language').addEventListener('change', () => {
  if (!languageLocked() && languages[$('source-language').value]) state.language = $('source-language').value;
  updateLanguageUI(); controls();
});
for (const id of ['connection-top', 'connection-open']) $(id).addEventListener('click', openConnection);
$('connection-close').addEventListener('click', () => $('connection-dialog').close());
$('connection-form').addEventListener('submit', async event => {
  event.preventDefault(); const key = $('api-key').value.trim(); $('api-key').value = ''; $('connect').disabled = true; $('connection-result').textContent = 'Comprobando conexión…';
  try { const result = await request('/api/connect', key ? { key } : {}); $('connection-result').textContent = result.message; await status(); }
  catch (error) { $('connection-result').textContent = error.message; await status(); } finally { $('connect').disabled = false; }
});
$('disconnect').addEventListener('click', async () => {
  $('enable-ai').checked = false; state.suggestions = [];
  try { await request('/api/disconnect'); $('connection-result').textContent = 'Clave eliminada de la memoria.'; await status(); } catch (error) { notify(error.message); }
});
$('enable-ai').addEventListener('change', () => {
  if ($('enable-ai').checked && !state.verified) { $('enable-ai').checked = false; openConnection(); $('connection-result').textContent = 'Conecta Groq para activar las sugerencias opcionales.'; }
  if (!$('enable-ai').checked) state.suggestions = [];
});
$('sample').addEventListener('click', () => { notify('Prueba local: no activa el micrófono.', true); translateText(languages[state.language].sample, true); });
$('text-form').addEventListener('submit', event => { event.preventDefault(); const text = $('manual-text').value.trim(); if (text && state.ready && !languageLocked()) { $('manual-text').value = ''; translateText(text); } });
$('retry').addEventListener('click', async () => { notify(''); await state.live?.retry(); controls(); });
$('clear').addEventListener('click', async () => {
  if ((state.entries.length || state.live?.paused) && !confirm('¿Empezar una nueva sesión? Se descartará el audio pendiente. Exporta primero para conservar el texto.')) return;
  if (state.live && !state.live.ended) {
    try { await request('/api/live/cancel', {}, false, state.live.headers()); }
    catch { notify('No se pudo liberar la escucha anterior. Cierra y vuelve a abrir Puente para reiniciar el motor.'); return; }
  }
  state.entries = []; state.rows.clear(); state.live = null; state.elapsed = 0; state.generation++; state.suggestions = [];
  document.querySelectorAll('.transcript-row').forEach(row => row.remove()); $('empty-state').hidden = false;
  $('answers').replaceChildren(node('div', 'answer-empty', 'Activa las sugerencias de Groq si quieres ayuda para responder.'));
  $('fragment-count').textContent = '0 fragmentos'; notify(''); updateLanguageUI(); controls();
});
$('export').addEventListener('click', () => {
  const sections = ['# Sesión de Puente Local', new Date().toLocaleString('es'), `Contexto: ${$('topic').value || 'Sin contexto'}`];
  for (const entry of state.entries) {
    sections.push(`## ${entry.at}${entry.final ? '' : ' · provisional'}`, `${languages[entry.language].name}: ${entry.text}`, `Español: ${entry.result?.translation || '[Pendiente]'}`);
    if (entry.result?.is_question) { sections.push(`Pregunta: ${entry.result.question_es}`, 'Sugerencias de IA para revisar:'); for (const answer of entry.result.answers || []) sections.push(`- ${languages[entry.language].name}: ${answerText(answer, entry.language)}\n  Español: ${answer.es}`); }
  }
  const url = URL.createObjectURL(new Blob([sections.join('\n\n')], { type: 'text/markdown;charset=utf-8' }));
  const link = node('a'); link.href = url; link.download = `puente-local-${new Date().toISOString().slice(0,10)}.md`;
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
setInterval(() => { const seconds = Math.floor((state.elapsed + (state.recording ? Date.now() - state.startedAt : 0)) / 1000); $('timer').textContent = `${String(Math.floor(seconds / 60)).padStart(2,'0')}:${String(seconds % 60).padStart(2,'0')}`; }, 1000);
window.addEventListener('beforeunload', event => { if (state.recording || state.starting || state.entries.length || (state.live && !state.live.ended)) { event.preventDefault(); event.returnValue = ''; } });
async function initialize() { const result = await status(); if (result !== 'ready' && result !== 'error') setTimeout(initialize, 2000); }
updateLanguageUI(); initialize(); controls();
