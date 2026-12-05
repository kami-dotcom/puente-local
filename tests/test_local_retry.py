"""Retry safety without loading models, calling a cloud API, or using NumPy."""
import io
import unittest
import uuid
import wave
from collections import Counter
from unittest.mock import Mock

from groq_client import APIError
from local_engine import LocalEngine


class Samples(list):
    def astype(self, dtype):
        return self

    def __truediv__(self, value):
        return Samples(sample / value for sample in self)


class FakeNumpy:
    float32 = 'float32'

    @staticmethod
    def zeros(length, dtype):
        return Samples([0] * length)

    @staticmethod
    def frombuffer(body, dtype):
        return Samples([0] * (len(body) // 2))


class Stream:
    def __init__(self, recognizer):
        self.recognizer = recognizer
        self.accepted = []

    def accept_waveform(self, rate, samples):
        self.accepted.append((rate, len(samples)))
        self.recognizer.call('accept_waveform')

    def input_finished(self):
        self.recognizer.call('input_finished')


class Recognizer:
    def __init__(self, frames, fail=None):
        self.frames = iter(frames)
        self.remaining = len(frames)
        self.text = ''
        self.endpoint = False
        self.calls = Counter()
        self.fail = fail
        self.stream = Stream(self)

    def call(self, operation):
        self.calls[operation] += 1
        if operation == self.fail:
            raise RuntimeError('decoder failed after changing its internal state')

    def create_stream(self):
        return self.stream

    def is_ready(self, stream):
        self.call('is_ready')
        return self.remaining > 0

    def decode_stream(self, stream):
        self.text, self.endpoint = next(self.frames)
        self.remaining -= 1
        self.call('decode_stream')

    def is_endpoint(self, stream):
        self.call('is_endpoint')
        return self.endpoint

    def get_result(self, stream):
        self.call('get_result')
        return self.text

    def reset(self, stream):
        self.text = ''
        self.endpoint = False
        self.call('reset')


def audio_body(frames=6400):
    output = io.BytesIO()
    with wave.open(output, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\0\0' * frames)
    return output.getvalue()


class LocalRetryTests(unittest.TestCase):
    def make_engine(self, frames, language='en', fail=None):
        engine = LocalEngine()
        engine.state = 'ready'
        engine.np = FakeNumpy()
        recognizer = Recognizer(frames, fail)
        engine.recognizers = {language: recognizer}
        engine.translate = Mock(side_effect=lambda text, source: 'ES: ' + text)
        token = str(uuid.uuid4())
        engine.start(token, language)
        return engine, recognizer, token

    def test_second_endpoint_translation_retries_without_reaccepting_or_losing_first_update(self):
        for language in ('ru', 'en'):
            with self.subTest(language=language):
                engine, recognizer, token = self.make_engine([('first phrase', True), ('second phrase', True)], language)
                engine.translate.side_effect = ['Primera frase', RuntimeError('temporary translator failure'), 'Segunda frase']
                body = audio_body()
                with self.assertRaisesRegex(RuntimeError, 'temporary translator failure'):
                    engine.audio(token, 0, body)
                self.assertEqual(engine.session['sequence'], 0)
                self.assertEqual(engine.session['samples'], 6400)
                self.assertEqual(engine.session['pending']['phase'], 'endpoint')
                self.assertEqual([update['id'] for update in engine.session['pending']['updates']], [0])
                self.assertEqual(recognizer.remaining, 0)

                calls_before = recognizer.calls.copy()
                for wrong_sequence, wrong_body in ((1, body), (0, audio_body(8000)), (0, None)):
                    with self.assertRaises(APIError) as error:
                        engine.audio(token, wrong_sequence, wrong_body)
                    self.assertEqual(error.exception.status, 409)
                    self.assertEqual(recognizer.calls, calls_before)

                result = engine.audio(token, 0, body)
                self.assertEqual([update['id'] for update in result['updates']], [0, 1])
                self.assertEqual([update['translation'] for update in result['updates']], ['Primera frase', 'Segunda frase'])
                self.assertTrue(all(update['final'] and update['language'] == language for update in result['updates']))
                self.assertEqual(recognizer.stream.accepted, [(16000, 6400)])
                self.assertEqual(recognizer.calls['decode_stream'], 2)
                self.assertEqual(recognizer.calls['reset'], 2)
                self.assertEqual(engine.session['samples'], 6400)
                self.assertEqual(engine.session['sequence'], 1)
                self.assertNotIn('pending', engine.session)
                self.assertEqual([call.args for call in engine.translate.call_args_list],
                                 [('First phrase.', language), ('Second phrase.', language), ('Second phrase.', language)])
                calls_before = recognizer.calls.copy()
                self.assertIs(engine.audio(token, 0, body), result)
                self.assertEqual(recognizer.calls, calls_before)

    def test_tail_translation_retries_preserve_audio_and_stop_padding(self):
        for stopping in (False, True):
            with self.subTest(stopping=stopping):
                engine, recognizer, token = self.make_engine([('last words', False)])
                engine.translate.side_effect = [RuntimeError('temporary translator failure'), 'Últimas palabras']
                body = None if stopping else audio_body()
                with self.assertRaises(RuntimeError):
                    engine.audio(token, 0, body)
                calls_before = recognizer.calls.copy()
                self.assertEqual(engine.session['pending']['phase'], 'tail')
                result = engine.audio(token, 0, body)
                self.assertEqual(recognizer.calls, calls_before)
                self.assertEqual(recognizer.stream.accepted, [(16000, 16000 if stopping else 6400)])
                self.assertEqual(recognizer.calls['input_finished'], int(stopping))
                self.assertEqual(result['ended'], stopping)
                self.assertEqual(result['updates'], [{'id': 0, 'text': 'last words', 'translation': 'Últimas palabras',
                                                     'final': stopping, 'language': 'en'}])
                self.assertEqual(engine.session['sequence'], 1)
                self.assertIs(engine.audio(token, 0, body), result)
                self.assertEqual(recognizer.calls, calls_before)

    def test_decoder_failures_invalidate_session_before_retry_can_repeat_audio(self):
        operations = ('accept_waveform', 'input_finished', 'is_ready', 'decode_stream', 'is_endpoint', 'get_result', 'reset')
        for operation in operations:
            with self.subTest(operation=operation):
                engine, recognizer, token = self.make_engine([('a phrase', True)], fail=operation)
                body = None if operation == 'input_finished' else audio_body()
                with self.assertRaises(APIError) as error:
                    engine.audio(token, 0, body)
                self.assertEqual(error.exception.status, 409)
                self.assertIn('nueva escucha', str(error.exception))
                self.assertTrue(engine.session['ended'])
                self.assertIsNone(engine.session['stream'])
                self.assertNotIn('pending', engine.session)
                calls_before = recognizer.calls.copy()
                with self.assertRaises(APIError):
                    engine.audio(token, 0, body)
                self.assertEqual(recognizer.calls, calls_before)
                with self.assertRaises(APIError):
                    engine.start(token, 'en')
                self.assertEqual(engine.start(str(uuid.uuid4()), 'en')['language'], 'en')


if __name__ == '__main__':
    unittest.main()
