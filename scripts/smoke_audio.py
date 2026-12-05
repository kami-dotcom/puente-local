"""Optional live test: a short public Russian sample, never the user's microphone."""
import array
import io
import json
from pathlib import Path
import urllib.request
import wave

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'https://raw.githubusercontent.com/wudale/whisper-asr-server/main/samples/ru.wav'


def post(path, data, mime='application/json'):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request('http://127.0.0.1:8765' + path, data=data,
        headers={'Content-Type': mime, 'X-Puente-Client': '1'})
    with opener.open(request, timeout=90) as response:
        return json.load(response)


def main():
    with urllib.request.urlopen(SOURCE, timeout=30) as response:
        source = response.read(1_000_000)
    with wave.open(io.BytesIO(source), 'rb') as audio:
        if audio.getsampwidth() != 2:
            raise RuntimeError('Se necesita una muestra PCM de 16 bits.')
        rate, channels = audio.getframerate(), audio.getnchannels()
        samples = array.array('h', audio.readframes(audio.getnframes()))
    # Linear resampling is sufficient for this short diagnostic fixture.
    mono = [sum(samples[i:i + channels]) / channels for i in range(0, len(samples), channels)]
    converted = array.array('h')
    for i in range(min(int(len(mono) * 16000 / rate), 16000 * 30)):
        position = i * rate / 16000
        left = int(position)
        right = min(left + 1, len(mono) - 1)
        converted.append(round(mono[left] * (1 - position + left) + mono[right] * (position - left)))
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000)
        audio.writeframes(converted.tobytes())
    transcript = post('/api/transcribe', buffer.getvalue(), 'audio/wav')
    translation = post('/api/analyze', json.dumps({'text': transcript['text'], 'topic': '', 'history': []}, ensure_ascii=False).encode())
    result = {'sample_source': SOURCE, 'transcription': transcript, 'analysis': translation}
    target = ROOT / 'test-results'
    target.mkdir(exist_ok=True)
    (target / 'live-audio.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    main()
