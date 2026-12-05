import { mergeWavBlobs } from './audio.js';

// Exactly one audio request in flight. Retries reuse the sequence and body;
// the server returns a cached result if the first response was lost.
export class LocalLive {
  constructor({ request, onResult, language = 'ru', onBusy = () => {}, onError = () => {}, onBacklog = () => {} }) {
    if (!['ru', 'en'].includes(language)) throw new Error('Elige ruso o inglés como idioma de origen.');
    Object.assign(this, { request, onResult, onBusy, onError, onBacklog });
    Object.defineProperty(this, 'language', { value: language, enumerable: true });
    this.token = crypto.randomUUID(); this.sequence = 0; this.queue = [];
    this.running = null; this.paused = false; this.finishing = false; this.ended = false;
    this.inFlight = null;
    this.started = false; this.startRequested = false; this.failureStatus = null;
  }
  headers() { return { 'X-Puente-Session': this.token, 'X-Puente-Sequence': String(this.sequence) }; }
  async start() {
    this.startRequested = true;
    try { await this.request('/api/live/start', { language: this.language }, false, this.headers()); }
    catch (error) { this.failureStatus = error.status; throw error; }
    this.failureStatus = null; this.started = true; this.pump();
  }
  push(blob, seconds) {
    if (this.ended) throw new Error('La escucha ya terminó.');
    this.queue.push({ blob, seconds });
    if (this.queue.reduce((sum, item) => sum + item.seconds, 0) > 20) this.onBacklog();
    this.pump();
  }
  pump() {
    if (!this.started || this.running || this.paused || this.ended) return this.running;
    // Defer the body one microtask so running is assigned before it can finish.
    this.running = Promise.resolve().then(() => this.drain()).finally(() => {
      this.running = null; this.onBusy(false);
      if (!this.paused && !this.ended && (this.queue.length || this.finishing)) this.pump();
    });
    return this.running;
  }
  async drain() {
    this.onBusy(true);
    try {
      while (this.queue.length || this.finishing) {
        if (!this.inFlight && this.queue.length) {
          const group = [this.queue[0]]; let seconds = group[0].seconds;
          for (const item of this.queue.slice(1)) {
            if (seconds + item.seconds > 2) break;
            group.push(item); seconds += item.seconds;
          }
          this.inFlight = { count: group.length, blob: await mergeWavBlobs(group.map(item => item.blob)) };
        }
        const stopping = !this.inFlight;
        const result = await this.request(stopping ? '/api/live/stop' : '/api/live/audio',
          stopping ? {} : this.inFlight.blob, !stopping, this.headers());
        this.sequence++;
        if (this.inFlight) this.queue.splice(0, this.inFlight.count);
        this.inFlight = null;
        this.onResult(result);
        if (stopping) { this.ended = true; break; }
      }
    } catch (error) { this.paused = true; this.failureStatus = error.status; this.onError(error); }
  }
  async finish() {
    if (!this.started) return;
    this.finishing = true;
    while (!this.ended && !this.paused) { this.pump(); await this.running; }
  }
  async retry() {
    if (this.failureStatus === 409) return;
    this.failureStatus = null; this.paused = false;
    if (!this.started) {
      this.onBusy(true);
      try { await this.start(); }
      catch (error) { this.paused = true; this.onError(error); this.onBusy(false); return; }
    }
    return this.pump();
  }
}
