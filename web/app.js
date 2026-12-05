import { AudioCapture, mergeWavBlobs } from './audio.js';
import { RequestPacer } from './pacing.js';

const $ = id => document.getElementById(id);
const state = { verified: false, hasKey: false, recording: false, starting: false, stopping: false,
  processing: false, paused: false, queue: [], entries: [], capture: null, elapsed: 0, startedAt: 0,
  speaking: false, phase: '' };
const pacer = new RequestPacer();
const sampleText = 'Сегодня мы изучаем закон сохранения энергии. Почему энергия не исчезает, а превращается из одной формы в другую?';

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}
function notify(message, success = false) {
  $('notice').textContent = message; $('notice').className = success ? 'notice success' : 'notice';
  $('notice').hidden = !message;
}
function controls() {
  $('start').disabled = state.stopping || (!state.recording && !state.starting && (state.processing || state.queue.length > 0));
  $('start').textContent = state.recording ? '■   Detener escucha' : state.starting ? 'Cancelar preparación' : '●   Empezar a escuchar';
  for (const id of ['source', 'interval']) $(id).disabled = state.recording || state.starting;
  for (const id of ['sample', 'translate-text', 'connect', 'disconnect']) $(id).disabled = state.recording || state.processing || state.starting;
  $('clear').disabled = state.recording || state.processing || state.starting || state.stopping;
  $('export').disabled = !state.entries.length;
  $('retry').disabled = state.processing || state.stopping;
  $('pending-bar').hidden = !state.paused || !state.queue.length;
  $('pending-label').textContent = `${state.queue.length} fragmento(s) pendiente(s). La escucha está detenida.`;
  $('recording-dot').className = state.recording ? 'dot recording' : 'dot';
  const listening = state.speaking ? 'Voz detectada' : 'Esperando voz';
  $('session-state').textContent = state.recording ? `Escucha activa · ${state.phase || listening}` : state.processing ? 'Terminando las traducciones…' : state.paused ? 'Sesión en pausa' : state.entries.length ? 'Escucha detenida' : 'Listo para una nueva sesión';
}
function updateUsage(usage) {
  if (!usage) return;
  $('usage-audio').textContent = `${(usage.audio_seconds / 60).toFixed(1)} min`;
  $('usage-requests').textContent = usage.text_requests.toLocaleString('es');
  $('usage-tokens').textContent = usage.tokens.toLocaleString('es');
}
async function request(path, data = {}, blob = false) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': blob ? 'audio/wav' : 'application/json', 'X-Puente-Client': '1' },
    body: blob ? data : JSON.stringify(data), signal: AbortSignal.timeout(75000),
  });
  const result = await response.json();
  updateUsage(result.usage);
  if (!response.ok) {
    const error = new Error(result.error || 'No se pudo completar la solicitud.');
    error.status = response.status; error.retryAfter = Number(result.retry_after);
    throw error;
  }
  return result;
}
async function status() {
  try {
    const response = await fetch('/api/status', { signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error('Servidor no disponible');
    const result = await response.json();
    state.verified = result.verified; state.hasKey = result.has_key;
    $('connection-label').textContent = result.verified ? 'Groq conectado' : result.has_key ? 'Clave sin verificar' : 'Sin conectar';
    $('connection-top').classList.toggle('connected', result.verified);
    $('connection-dot').classList.toggle('teal', result.verified);
    updateUsage(result.usage);
  } catch { notify('No se pudo contactar con el servidor local. Abre Puente.exe.'); }
}
function openConnection() {
  $('connection-dialog').showModal();
  $('api-key').focus();
  status();
}
async function requireConnection() {
  await status();
  if (state.verified) return true;
  openConnection();
  $('connection-result').textContent = 'Conecta la clave antes de empezar. Puedes comprobar la clave existente dejando el campo vacío.';
  return false;
}
function createEntry(item) {
  const empty = $('empty-state');
  if (empty) empty.hidden = true;
  const entry = { text: item.text, at: item.at, result: null, row: node('article', 'transcript-row') };
  entry.meta = node('div', 'row-meta');
  entry.meta.append(node('span', '', item.at));
  if (item.sample) entry.meta.append(node('span', 'question-tag', 'PRUEBA DE TEXTO'));
  entry.translation = node('p', 'translated translation-wait', 'Traduciendo…');
  const original = node('p', 'original', item.text); original.lang = 'ru';
  const text = node('div', 'row-text'); text.append(original, entry.translation);
  entry.row.append(entry.meta, text); $('conversation').append(entry.row);
  state.entries.push(entry);
  $('fragment-count').textContent = `${state.entries.length} ${state.entries.length === 1 ? 'fragmento' : 'fragmentos'}`;
  $('conversation').scrollTop = $('conversation').scrollHeight;
  return entry;
}
function showAnswers(entry) {
  const target = $('answers'); target.replaceChildren();
  const block = node('div', 'question-block');
  block.append(node('span', 'question-tag', `PREGUNTA · ${entry.at}`), node('p', '', entry.result.question_es));
  target.append(block);
  if (entry.result.needs_context) target.append(node('p', 'context-warning', 'Faltan datos para responder con certeza. Estas opciones piden aclaración.'));
  for (const answer of entry.result.answers) {
    const card = node('div', 'answer-card');
    const russian = node('p', 'answer-ru', answer.ru); russian.lang = 'ru';
    const copy = node('button', '', 'Copiar respuesta en ruso ↗');
    copy.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(answer.ru); copy.textContent = 'Copiada ✓'; }
      catch { notify('No se pudo copiar. Selecciona el texto de la respuesta para copiarlo.'); }
    });
    card.append(node('span', 'answer-kind', answer.kind), russian, node('p', 'answer-es', answer.es), copy);
    target.append(card);
  }
  if (!entry.result.answers.length) target.append(node('p', 'context-warning', 'No se generó una sugerencia para esta pregunta.'));
}
function enqueue(item) {
  item.at = new Date().toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  item.topic = $('topic').value;
  state.queue.push(item);
  if ((state.queue.reduce((sum, pending) => sum + (pending.seconds || 0), 0) > 45 || state.queue.length > 30) && state.recording && !state.stopping) {
    notify('El procesamiento va más lento que la conversación. Se detuvo la captura para terminar los fragmentos pendientes.');
    stopCapture();
  }
  controls(); drain();
}
async function drain() {
  if (state.processing || state.paused || !state.queue.length) return;
  state.processing = true; controls();
  while (state.queue.length && !state.paused) {
    let item = state.queue[0];
    try {
      if (item.text === undefined) {
        await pacer.wait('audio', () => { state.phase = 'Preparando la siguiente frase…'; controls(); });
        // Coalesce pending phrases if the network is slower than the speaker.
        // Every sample stays in order and no request exceeds the WAV limit.
        const group = [item]; let duration = item.seconds || 0;
        for (const pending of state.queue.slice(1)) {
          if (pending.text !== undefined || pending.topic !== item.topic || duration + pending.seconds > 12) break;
          group.push(pending); duration += pending.seconds;
        }
        if (group.length > 1) {
          const blob = await mergeWavBlobs(group.map(pending => pending.blob));
          item = { ...item, blob, seconds: duration };
          state.queue.splice(0, group.length, item);
        }
        state.phase = 'Transcribiendo…'; controls();
        const result = await request('/api/transcribe', item.blob, true);
        item.text = result.text;
        item.blob = null;
      }
      if (!item.text.trim()) { state.queue.shift(); continue; }
      if (!item.entry) item.entry = createEntry(item);
      const history = state.entries.filter(entry => entry !== item.entry && entry.result).slice(-3).map(entry => entry.text);
      await pacer.wait('text', () => { state.phase = 'Preparando la siguiente traducción…'; controls(); });
      state.phase = 'Traduciendo…'; controls();
      const result = await request('/api/analyze', { text: item.text, topic: item.topic, history });
      item.entry.result = result;
      item.entry.translation.textContent = result.translation;
      item.entry.translation.classList.remove('translation-wait');
      if (result.is_question) {
        item.entry.meta.append(node('span', 'question-tag', 'PREGUNTA'));
        showAnswers(item.entry);
      }
      state.queue.shift();
      $('conversation').scrollTop = $('conversation').scrollHeight;
    } catch (error) {
      if (error.status === 429 && error.retryAfter > 0 && error.retryAfter <= 60 && (item.retries || 0) < 2) {
        item.retries = (item.retries || 0) + 1;
        state.phase = `Esperando la API · ${Math.ceil(error.retryAfter)} s`; controls();
        await new Promise(resolve => setTimeout(resolve, Math.ceil(error.retryAfter) * 1000));
        continue;
      }
      state.paused = true;
      if (item.entry) item.entry.translation.textContent = 'Traducción pendiente. Puedes reintentar.';
      notify(error.name === 'TimeoutError' ? 'La respuesta tardó demasiado. El fragmento sigue pendiente.' : error.message);
      await stopCapture();
      await status();
    }
    controls();
  }
  state.processing = false; state.phase = ''; controls();
}
async function startCapture() {
  if (state.starting) { await state.capture?.stop(false); return; }
  if (state.recording) return stopCapture();
  if (state.starting || state.processing || state.queue.length) return;
  if (!await requireConnection()) return;
  state.starting = true; state.paused = false; controls(); notify('');
  const capture = new AudioCapture({ seconds: $('interval').value === 'auto' ? undefined : Number($('interval').value),
    onChunk: (blob, seconds) => enqueue({ blob, seconds }), onLevel: level => { $('level').value = level; },
    onActivity: speaking => { state.speaking = speaking; controls(); },
    onEnded: () => { notify('Se terminó de compartir el audio. Puedes iniciar otra captura.'); stopCapture(); },
  });
  state.capture = capture;
  try {
    await capture.start($('source').value);
    state.recording = true; state.startedAt = Date.now();
    notify($('interval').value === 'auto' ? 'Escucha automática activada. Habla con normalidad: traduciré al detectar una pausa y seguiré escuchando hasta que pulses Detener.' : 'Escuchando continuamente en modo ahorro. La traducción se actualiza cada 30 segundos.', true);
  } catch (error) { state.capture = null; notify(error.message); }
  finally { state.starting = false; controls(); }
}
async function stopCapture() {
  if (!state.capture || state.stopping) return;
  state.stopping = true;
  if (state.recording) state.elapsed += Date.now() - state.startedAt;
  state.recording = false; controls();
  await state.capture.stop();
  state.capture = null; state.stopping = false; state.speaking = false; controls();
}

$('start').addEventListener('click', startCapture);
$('interval').addEventListener('change', () => {
  $('mode-hint').textContent = $('interval').value === 'auto'
    ? 'Activa la escucha una vez. La traducción aparece al hacer una pausa y la escucha continúa. El modo automático usa más cuota de la API.'
    : 'Escucha continua con traducciones cada 30 segundos. Este modo reduce las solicitudes y el consumo de la API.';
});
for (const id of ['connection-top', 'connection-open']) $(id).addEventListener('click', openConnection);
$('connection-close').addEventListener('click', () => $('connection-dialog').close());
$('connection-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (state.recording || state.processing) return;
  const key = $('api-key').value.trim(); $('api-key').value = '';
  $('connect').disabled = true; $('connection-result').textContent = 'Comprobando la clave y los modelos…';
  try {
    const result = await request('/api/connect', key ? { key } : {});
    $('connection-result').textContent = result.message;
    notify('Groq conectado. Ya puedes probar una frase o empezar a escuchar.', true);
    await status();
  } catch (error) { $('connection-result').textContent = error.message; await status(); }
  finally { controls(); }
});
$('disconnect').addEventListener('click', async () => {
  try { await request('/api/disconnect'); $('connection-result').textContent = 'Clave eliminada de la memoria del servidor.'; await status(); }
  catch (error) { notify(error.message); }
});
$('sample').addEventListener('click', async () => {
  if (!await requireConnection()) return;
  notify('Prueba real de texto: esta frase se envía a Groq. No se activa el micrófono.', true);
  enqueue({ text: sampleText, sample: true });
});
$('text-form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = $('manual-text').value.trim();
  if (!text || !await requireConnection()) return;
  $('manual-text').value = ''; enqueue({ text });
});
$('retry').addEventListener('click', async () => {
  if (!await requireConnection()) return;
  state.paused = false; notify(''); drain();
});
$('clear').addEventListener('click', () => {
  if ((state.entries.length || state.queue.length) && !confirm('¿Empezar una nueva sesión? Exporta primero si quieres conservar esta conversación.')) return;
  state.entries = []; state.queue = []; state.elapsed = 0; state.paused = false;
  document.querySelectorAll('.transcript-row').forEach(row => row.remove());
  $('empty-state').hidden = false; $('answers').replaceChildren(node('div', 'answer-empty', 'Las sugerencias aparecerán cuando se detecte una pregunta.'));
  $('fragment-count').textContent = '0 fragmentos'; notify(''); controls();
});
$('export').addEventListener('click', () => {
  const sections = ['# Sesión de Puente', new Date().toLocaleString('es'), `Contexto: ${$('topic').value || 'Sin contexto'}`];
  for (const entry of state.entries) {
    sections.push(`## ${entry.at}`, `Ruso: ${entry.text}`, `Español: ${entry.result?.translation || '[Traducción pendiente]'}`);
    if (entry.result?.is_question) {
      sections.push(`Pregunta: ${entry.result.question_es}`, 'Sugerencias de IA para revisar:');
      for (const answer of entry.result.answers) sections.push(`- ${answer.ru}\n  ${answer.es}`);
    }
  }
  const url = URL.createObjectURL(new Blob([sections.join('\n\n')], { type: 'text/markdown;charset=utf-8' }));
  const link = node('a'); link.href = url; link.download = `puente-${new Date().toISOString().slice(0, 10)}.md`;
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
setInterval(() => {
  const seconds = Math.floor((state.elapsed + (state.recording ? Date.now() - state.startedAt : 0)) / 1000);
  $('timer').textContent = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
}, 1000);
window.addEventListener('beforeunload', event => {
  if (state.recording || state.processing || state.entries.length || state.queue.length) { event.preventDefault(); event.returnValue = ''; }
});
status(); controls();
