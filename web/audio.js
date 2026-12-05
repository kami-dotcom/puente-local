export function wavBlob(samples) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(bytes);
  const write = (offset, text) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  write(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); write(8, 'WAVE');
  write(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, 1, true); view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); write(36, 'data');
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((value, i) => {
    const s = Math.max(-1, Math.min(1, value));
    view.setInt16(44 + i * 2, s < 0 ? s * 32768 : s * 32767, true);
  });
  return new Blob([bytes], { type: 'audio/wav' });
}

export async function mergeWavBlobs(blobs) {
  if (blobs.length === 1) return blobs[0];
  const buffers = await Promise.all(blobs.map(blob => blob.arrayBuffer()));
  const length = buffers.reduce((sum, buffer) => sum + buffer.byteLength - 44, 0);
  const combined = new Uint8Array(44 + length);
  combined.set(new Uint8Array(buffers[0], 0, 44));
  let offset = 44;
  for (const buffer of buffers) {
    const samples = new Uint8Array(buffer, 44);
    combined.set(samples, offset); offset += samples.length;
  }
  const header = new DataView(combined.buffer);
  header.setUint32(4, length + 36, true); header.setUint32(40, length, true);
  return new Blob([combined], { type: 'audio/wav' });
}

// Energy-based pause detection. Keeps a short lead-in to protect word onsets,
// ignores brief clicks and bounds continuous speech without stopping the mic.
export class SpeechSegmenter {
  constructor({ onChunk, onActivity = () => {} }) {
    this.onChunk = onChunk; this.onActivity = onActivity;
    this.parts = []; this.length = 0; this.voiceSamples = 0; this.silence = 0;
    this.lead = new Float32Array(0); this.active = false;
    this.frame = new Float32Array(320); this.frameLength = 0;
  }
  accept(samples) {
    let offset = 0;
    while (offset < samples.length) {
      const count = Math.min(320 - this.frameLength, samples.length - offset);
      this.frame.set(samples.subarray(offset, offset + count), this.frameLength);
      this.frameLength += count; offset += count;
      if (this.frameLength === 320) {
        this.process(this.frame.slice()); this.frameLength = 0;
      }
    }
  }
  process(part) {
    const voiced = Math.sqrt(part.reduce((sum, value) => sum + value * value, 0) / part.length) > .0035;
    if (!this.active && !voiced) {
      const lead = new Float32Array(this.lead.length + part.length);
      lead.set(this.lead); lead.set(part, this.lead.length);
      this.lead = lead.slice(-3200);
      return;
    }
    if (!this.active) {
      this.active = true; this.onActivity(true);
      if (this.lead.length) { this.parts.push(this.lead); this.length += this.lead.length; }
      this.lead = new Float32Array(0);
    }
    this.parts.push(part); this.length += part.length;
    if (voiced) { this.voiceSamples += part.length; this.silence = 0; }
    else this.silence += part.length;
    if (this.silence >= 10400 || this.length >= 96000) this.emit();
  }
  emit() {
    if (this.voiceSamples >= 1920) {
      const samples = new Float32Array(this.length);
      let offset = 0;
      for (const part of this.parts) { samples.set(part, offset); offset += part.length; }
      this.onChunk(wavBlob(samples), this.length / 16000);
    }
    this.parts = []; this.length = 0; this.voiceSamples = 0; this.silence = 0;
    if (this.active) { this.active = false; this.onActivity(false); }
  }
  finish(flush) {
    if (flush && this.frameLength) this.process(this.frame.slice(0, this.frameLength));
    this.frameLength = 0;
    if (!flush) this.voiceSamples = 0;
    this.emit(); this.lead = new Float32Array(0);
  }
}

export class AudioCapture {
  constructor({ seconds, rawChunks = false, onChunk, onLevel, onEnded, onActivity }) {
    this.rawChunks = rawChunks;
    this.maxSamples = seconds * 16000;
    this.onChunk = onChunk; this.onLevel = onLevel; this.onEnded = onEnded;
    this.streams = []; this.parts = []; this.length = 0; this.voiced = false;
    this.segmenter = seconds ? null : new SpeechSegmenter({ onChunk, onActivity });
    this.cancelPromise = new Promise(resolve => { this.cancelResolve = resolve; });
  }
  async permission(promise) {
    const stream = await Promise.race([promise.then(value => {
      if (this.stopping) { value.getTracks().forEach(track => track.stop()); return null; }
      return value;
    }), this.cancelPromise]);
    if (!stream) throw new Error('Preparación cancelada. Puedes volver a intentarlo en Chrome o Edge.');
    return stream;
  }
  async start(source) {
    if (!navigator.mediaDevices || !window.AudioWorkletNode) {
      throw new Error('Abre Puente en una versión reciente de Chrome o Edge, en la dirección local indicada.');
    }
    try {
      if (source !== 'microphone') {
        const stream = await this.permission(navigator.mediaDevices.getDisplayMedia({
          video: true, audio: true, systemAudio: 'include', surfaceSwitching: 'include',
        }));
        this.streams.push(stream);
        if (!stream.getAudioTracks().length) {
          throw new Error('No se compartió audio. Selecciona la pestaña o pantalla de tu clase y activa «Compartir audio».');
        }
      }
      if (source !== 'system') {
        this.streams.push(await this.permission(navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true }, video: false,
        })));
      }
      this.context = new AudioContext({ sampleRate: 16000 });
      if (this.context.sampleRate !== 16000) throw new Error('El navegador no admite captura a 16 kHz. Prueba Chrome o Edge.');
      await this.context.audioWorklet.addModule('/capture-worklet.js');
      this.worklet = new AudioWorkletNode(this.context, 'puente-capture');
      this.worklet.port.onmessage = ({ data }) => {
        if (data.flushed) { this.flushResolve?.(); return; }
        if (data.samples) this.accept(data.samples);
      };
      for (const stream of this.streams) {
        const audioOnly = new MediaStream(stream.getAudioTracks());
        this.context.createMediaStreamSource(audioOnly).connect(this.worklet);
        for (const track of stream.getTracks()) track.onended = () => {
          if (!this.stopping) this.onEnded();
        };
      }
      this.worklet.connect(this.context.destination);
      await this.context.resume();
    } catch (error) {
      await this.stop(false);
      if (error.name === 'NotAllowedError') throw new Error('Se canceló o denegó el permiso de audio. Puedes volver a intentarlo.');
      if (error.name === 'NotFoundError') throw new Error('No se encontró un micrófono disponible.');
      throw error;
    }
  }
  accept(samples) {
    if (this.segmenter) {
      let power = 0;
      for (const sample of samples) power += sample * sample;
      this.onLevel(Math.min(1, Math.sqrt(power / samples.length) * 8));
      this.segmenter.accept(samples);
      return;
    }
    let offset = 0;
    while (offset < samples.length) {
      const part = samples.slice(offset, offset + Math.min(this.maxSamples - this.length, samples.length - offset));
      let power = 0;
      for (const sample of part) power += sample * sample;
      const rms = Math.sqrt(power / part.length);
      this.voiced ||= rms > 0.002;
      this.onLevel(Math.min(1, rms * 8));
      this.parts.push(part); this.length += part.length; offset += part.length;
      if (this.length === this.maxSamples) this.flushChunk();
    }
  }
  flushChunk() {
    if (this.segmenter) { this.segmenter.finish(true); return; }
    if ((this.rawChunks && this.length > 0) || (this.length >= 1600 && this.voiced)) {
      const data = new Float32Array(this.rawChunks ? Math.max(1600, this.length) : this.length);
      let offset = 0;
      for (const part of this.parts) { data.set(part, offset); offset += part.length; }
      this.onChunk(wavBlob(data), data.length / 16000);
    }
    this.parts = []; this.length = 0; this.voiced = false;
  }
  async stop(flush = true) {
    if (this.stopping) return;
    this.stopping = true;
    this.cancelResolve(null);
    if (this.worklet) {
      await new Promise(resolve => {
        const timeout = setTimeout(resolve, 250);
        this.flushResolve = () => { clearTimeout(timeout); resolve(); };
        this.worklet.port.postMessage('flush');
      });
    }
    for (const stream of this.streams) for (const track of stream.getTracks()) { track.onended = null; track.stop(); }
    if (this.context && this.context.state !== 'closed') await this.context.close();
    if (flush) this.flushChunk();
    else { this.segmenter?.finish(false); this.parts = []; this.length = 0; }
    this.onLevel(0);
  }
}
