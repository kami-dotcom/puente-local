"""Repeatable offline inference check, also included in the portable self-test."""
import io
import time
import uuid
import wave
from languages import validate_language


def benchmark(engine, language='ru'):
    engine.ready()
    language = validate_language(language)
    np = engine.np
    folder = engine.directory / ('asr' if language == 'ru' else 'asr-en')
    sample = folder / '0.wav'
    if not sample.is_file():
        sample = folder / 'test_wavs' / '0.wav'
    with wave.open(str(sample), 'rb') as source:
        rate = source.getframerate()
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2')
    if rate != 16000:
        samples = np.interp(np.arange(len(samples) * 16000 // rate) * rate / 16000,
                            np.arange(len(samples)), samples).astype('<i2')
    token = str(uuid.uuid4()); engine.start(token, language)
    updates, timings, first_partial, sequence = [], [], None, 0
    for offset in range(0, len(samples), 6400):
        chunk = samples[offset:offset + 6400]
        if len(chunk) < 1600:
            chunk = np.pad(chunk, (0, 1600 - len(chunk)))
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000); wav.writeframes(chunk.tobytes())
        started = time.perf_counter()
        result = engine.audio(token, sequence, buffer.getvalue()); sequence += 1
        timings.append(time.perf_counter() - started)
        if result['updates'] and first_partial is None:
            first_partial = round((offset + len(chunk)) / 16000, 2)
        updates.extend(result['updates'])
    started = time.perf_counter()
    final = engine.audio(token, sequence)
    timings.append(time.perf_counter() - started); updates.extend(final['updates'])
    assert final['ended'] and any(item['final'] for item in updates), 'No final speech result'
    assert engine.audio(token, sequence) == final, 'Final retry duplicated audio'
    complete = [item for item in updates if item['final']]
    text = ' '.join(item['text'] for item in complete)
    assert all(item['language'] == language for item in updates), 'Wrong stream language'
    if language == 'ru':
        assert 'бригад' in text and 'жду' in text, text
    else:
        assert 'yellow lamps' in text.lower() and 'brothels' in text.lower(), text
        # All-caps ASR must be sentence-cased before translation: otherwise this
        # small model treats YELLOW as an unknown name and loses the color.
        assert 'amarill' in ' '.join(item['translation'] for item in complete).lower(), complete
    started = time.perf_counter()
    phrase = ('Мы не переносим встречу. Она начнётся завтра в 15:30.' if language == 'ru'
              else 'We are not cancelling the meeting. It will start tomorrow at 15:30.')
    translated = engine.translate(phrase, language)
    translation_ms = round((time.perf_counter() - started) * 1000)
    assert '15:30' in translated and 'no ' in translated.lower(), translated
    return dict(language=language, audio_seconds=round(len(samples) / 16000, 2), compute_seconds=round(sum(timings), 3),
        max_chunk_ms=round(max(timings) * 1000), first_text_at_audio_seconds=first_partial,
        final_updates=complete, partial_count=len(updates) - len(complete), text_translation=translated,
        text_translation_ms=translation_ms)


if __name__ == '__main__':
    import json
    from pathlib import Path
    from local_engine import LocalEngine
    engine = LocalEngine(); started = time.perf_counter(); engine.start_loading(); engine.loader.join(60)
    report = {'load_seconds': round(time.perf_counter() - started, 3),
              'languages': {language: benchmark(engine, language) for language in ('ru', 'en')}}
    target = Path('test-results/local-benchmark-0.4.0.json'); target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))
