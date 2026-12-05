"""Offline streaming speech and Argos/CTranslate2 translation into Spanish.

No downloader or network client is imported here. Models live beside the app.
Callers serialize inference with ``lock``; status stays available while loading.
"""
import hashlib
import io
import json
import re
import threading
import time
import wave
from groq_client import APIError
from runtime_paths import model_directory
from languages import LANGUAGES, validate_language


class LocalEngine:
    def __init__(self, directory=None):
        self.directory = directory or model_directory()
        self.lock = threading.Lock()
        self.state = 'idle'
        self.error = ''
        self.session = None
        self.loader = None

    def start_loading(self):
        with self.lock:
            if self.state != 'idle':
                return
            self.state = 'loading'
            self.loader = threading.Thread(target=self._load, daemon=True)
            self.loader.start()

    def _load(self):
        try:
            import numpy as np
            import sherpa_onnx
            import ctranslate2
            import sentencepiece
            root = self.directory
            required = [root / 'asr' / 'model.onnx', root / 'asr' / 'tokens.txt']
            english = root / 'asr-en'
            encoder = english / 'encoder-epoch-99-avg-1-chunk-16-left-128.int8.onnx'
            decoder = english / 'decoder-epoch-99-avg-1-chunk-16-left-128.onnx'
            joiner = english / 'joiner-epoch-99-avg-1-chunk-16-left-128.int8.onnx'
            required += [encoder, decoder, joiner, english / 'tokens.txt']
            for pair in ('ru-en', 'en-es'):
                required += [root / pair / 'model' / 'model.bin', root / pair / 'sentencepiece.model']
            if not all(path.is_file() for path in required):
                raise FileNotFoundError('Faltan modelos. Conserva la carpeta models junto a Puente.exe.')
            self.np = np
            russian = sherpa_onnx.OnlineRecognizer.from_t_one_ctc(
                tokens=str(root / 'asr' / 'tokens.txt'), model=str(root / 'asr' / 'model.onnx'),
                num_threads=4, enable_endpoint_detection=True,
                rule1_min_trailing_silence=2.4, rule2_min_trailing_silence=.7,
                rule3_min_utterance_length=12, provider='cpu')
            english_recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
                tokens=str(english / 'tokens.txt'), encoder=str(encoder), decoder=str(decoder), joiner=str(joiner),
                num_threads=4, sample_rate=16000, feature_dim=80, model_type='zipformer2',
                enable_endpoint_detection=True, rule1_min_trailing_silence=2.4,
                rule2_min_trailing_silence=.7, rule3_min_utterance_length=12, provider='cpu')
            self.recognizers = {'ru': russian, 'en': english_recognizer}
            self.translators = {}
            for pair in ('ru-en', 'en-es'):
                folder = root / pair
                tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(folder / 'sentencepiece.model'))
                translator = ctranslate2.Translator(str(folder / 'model'), device='cpu', compute_type='int8',
                                                    intra_threads=4, inter_threads=1)
                metadata = json.loads((folder / 'metadata.json').read_text(encoding='utf-8'))
                self.translators[pair] = (tokenizer, translator, metadata.get('target_prefix', ''))
            # Warm both translation models before reporting readiness.
            self.translate('Привет.')
            self.state = 'ready'
        except Exception as error:
            self.error = f'{type(error).__name__}: {error}'
            self.state = 'error'

    def status(self):
        return {'state': self.state, 'error': self.error, 'languages': LANGUAGES}

    def ready(self):
        if self.state != 'ready':
            raise APIError(self.error or 'Los modelos locales se están preparando. Espera unos segundos.', 503)

    def translate(self, text, language='ru'):
        language = validate_language(language)
        # Short sentence batches prevent the model's token ceiling from silently
        # truncating a long pasted paragraph. No external sentence-splitter needed.
        parts = re.split(r'(?<=[.!?;\n])\s+', text.strip())
        chunks = []
        for part in parts:
            words, current = part.split(), []
            for word in words:
                if current and len(' '.join(current)) + len(word) > 220:
                    chunks.append(' '.join(current)); current = []
                current.append(word)
            if current:
                chunks.append(' '.join(current))
        pairs = ('ru-en', 'en-es') if language == 'ru' else ('en-es',)
        for pair in pairs:
            tokenizer, translator, prefix = self.translators[pair]
            inputs = [tokenizer.encode(part, out_type=str) for part in chunks]
            if not inputs:
                return ''
            # Reject pathological unbroken inputs rather than silently dropping text.
            if any(len(tokens) > 512 for tokens in inputs):
                raise ValueError('Divide el texto en frases más cortas para traducirlo.')
            results = translator.translate_batch(inputs, beam_size=4, num_hypotheses=1,
                max_input_length=0, max_decoding_length=512, length_penalty=.2,
                replace_unknowns=True, target_prefix=[[prefix]] * len(inputs) if prefix else None)
            chunks = [tokenizer.decode(result.hypotheses[0]).strip() for result in results]
            if prefix:
                chunks = [part.removeprefix(prefix).strip() for part in chunks]
        return ' '.join(chunks)

    def start(self, token, language='ru'):
        self.ready()
        language = validate_language(language)
        if not re.fullmatch(r'[a-zA-Z0-9-]{16,64}', token or ''):
            raise ValueError('Identificador de sesión no válido.')
        if self.session and self.session['token'] == token:
            if self.session['ended'] or self.session['language'] != language:
                raise APIError('La sesión ya terminó o usa otro idioma. Inicia una nueva escucha.', 409)
            return {'session': token, 'language': language}
        if self.session and not self.session['ended'] and time.monotonic() - self.session['seen'] < 120:
            raise APIError('Hay otra escucha activa. Detén la sesión anterior antes de empezar.', 409)
        recognizer = self.recognizers[language]
        self.session = dict(token=token, language=language, stream=recognizer.create_stream(), sequence=0,
            seen=time.monotonic(), ended=False, segment=0, samples=0, translated_at=-16000,
            last_text='', last_translation='', cached=None, fingerprint=None)
        return {'session': token, 'language': language}

    def cancel(self, token):
        if self.session and self.session['token'] == token:
            self.session['ended'] = True
            self.session['stream'] = None
            self.session.pop('pending', None)
        return {'ended': True}

    def audio(self, token, sequence, body=None):
        self.ready()
        s = self.session
        if not s or token != s['token']:
            raise APIError('La sesión local ya no está disponible. Inicia una nueva escucha.', 409)
        fingerprint = hashlib.sha256(body if body is not None else b'STOP').hexdigest()
        if sequence == s['sequence'] - 1 and fingerprint == s['fingerprint']:
            s['seen'] = time.monotonic()
            return s['cached']
        if sequence != s['sequence'] or s['ended']:
            raise APIError('El orden del audio no coincide. Conserva esta ventana para reintentar.', 409)
        pending = s.get('pending')
        if pending and fingerprint != pending['fingerprint']:
            raise APIError('Hay audio pendiente. Reintenta el mismo fragmento antes de continuar.', 409)
        s['seen'] = time.monotonic()
        stream = s['stream']
        recognizer = self.recognizers[s['language']]

        def recognize(method, *args):
            try:
                return method(*args)
            except Exception as error:
                # Decoder state cannot be rolled back after a partial mutation.
                s['ended'] = True
                s['stream'] = None
                s.pop('pending', None)
                raise APIError('El reconocimiento local falló. Inicia una nueva escucha; este audio no puede reintentarse.', 409) from error

        def update_from_text(final):
            # Keep translation separate from recognizer calls so its failures
            # can retry the captured text without advancing the decoder again.
            text = pending['text']
            if not text:
                return None
            if text != s['last_text']:
                # This English ASR emits all caps. The translation model was
                # trained on normal sentence case; keep ASR output untouched.
                sentence = text.capitalize() if s['language'] == 'en' and text.isupper() else text[0].upper() + text[1:]
                if sentence[-1] not in '.!?':
                    sentence += '.'
                s['last_translation'] = self.translate(sentence, s['language'])
                s['last_text'] = text
            s['translated_at'] = s['samples']
            return dict(id=s['segment'], text=text, translation=s['last_translation'], final=final, language=s['language'])

        if pending is None:
            if body is None:
                samples = self.np.zeros(16000, dtype=self.np.float32)
            else:
                with wave.open(io.BytesIO(body), 'rb') as wav:
                    samples = self.np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(self.np.float32) / 32768
            pending = dict(fingerprint=fingerprint, stopping=body is None, phase='decode', text='', updates=[])
            s['pending'] = pending
            recognize(stream.accept_waveform, 16000, samples)
            s['samples'] += len(samples)
            if pending['stopping']:
                recognize(stream.input_finished)

        # A failed translation leaves this journal at its endpoint or tail.
        # An exact retry resumes there, retaining already completed updates.
        while pending['phase'] != 'done':
            if pending['phase'] == 'decode':
                if not recognize(recognizer.is_ready, stream):
                    pending['text'] = recognize(recognizer.get_result, stream)
                    pending['phase'] = 'tail'
                    continue
                recognize(recognizer.decode_stream, stream)
                if recognize(recognizer.is_endpoint, stream):
                    pending['text'] = recognize(recognizer.get_result, stream)
                    pending['phase'] = 'endpoint'
            elif pending['phase'] == 'endpoint':
                update = update_from_text(final=True)
                if update:
                    pending['updates'].append(update)
                    s['segment'] += 1
                recognize(recognizer.reset, stream)
                s['last_text'] = ''; s['last_translation'] = ''
                pending['phase'] = 'decode'
            elif pending['phase'] == 'tail':
                text = pending['text']
                if text and (pending['stopping'] or (text != s['last_text'] and s['samples'] - s['translated_at'] >= 12800)):
                    pending['updates'].append(update_from_text(final=pending['stopping']))
                pending['phase'] = 'done'
        if pending['stopping']:
            s['ended'] = True
            s['stream'] = None
        result = {'updates': pending['updates'], 'ended': s['ended'], 'language': s['language']}
        s['sequence'] += 1
        s['fingerprint'], s['cached'] = fingerprint, result
        s.pop('pending', None)
        return result
