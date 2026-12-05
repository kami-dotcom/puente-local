import importlib.util
import json
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from unittest.mock import patch
import server
from groq_client import APIError
from local_engine import LocalEngine
from local_benchmark import benchmark
from test_server import wav


@unittest.skipUnless(importlib.util.find_spec('sherpa_onnx'), 'Requires the local runtime')
class LocalIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A real model test with external-network entry points forbidden.
        cls.engine = LocalEngine(); cls.engine.start_loading(); cls.engine.loader.join(60); cls.engine.ready()
        cls.patch = patch.object(server, 'LOCAL', cls.engine); cls.patch.start()
        cls.http = server.make_server(0)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True); cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.http.server_port}'
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown(); cls.http.server_close(); cls.thread.join(); cls.patch.stop()

    def post(self, path, body=b'{}', **headers):
        request = urllib.request.Request(self.base + path, data=body, headers={'X-Puente-Client': '1', **headers})
        with self.opener.open(request, timeout=10) as response:
            return json.loads(response.read())

    def test_real_speech_and_translation_without_network(self):
        with patch.object(server.CLIENT, 'request', side_effect=AssertionError('Cloud called')):
            for language in ('en', 'ru'):
                with self.subTest(language=language):
                    result = benchmark(self.engine, language)
                    self.assertGreater(result['partial_count'], 0)
                    self.assertLess(result['compute_seconds'], result['audio_seconds'])

    def test_local_http_without_key_and_independent_of_busy_groq(self):
        with patch.object(server.CLIENT, 'verified', False), patch.object(server.CLIENT, 'request', side_effect=AssertionError('Cloud called')):
            with server.LOCK:
                result = self.post('/api/translate', json.dumps({'text': 'Привет.'}).encode())
            self.assertTrue(result['translation'])
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post('/api/suggest', b'{"text":"hello"}')
            self.assertEqual(error.exception.code, 401)

    def test_english_translation_uses_only_the_direct_english_spanish_model(self):
        tokenizer, translator, prefix = self.engine.translators['ru-en']
        with patch.dict(self.engine.translators, {'ru-en': (tokenizer, None, prefix)}):
            result = self.post('/api/translate', json.dumps({'text': 'We will not cancel the meeting.', 'language': 'en'}).encode())
        self.assertEqual(result['language'], 'en')
        self.assertIn('no ', result['translation'].lower())
        self.assertIn('reuni', result['translation'].lower())

    def test_english_stream_language_is_fixed_and_retries_are_idempotent(self):
        token = str(uuid.uuid4()); headers = {'X-Puente-Session': token}
        try:
            result = self.post('/api/live/start', b'{"language":"en"}', **headers)
            self.assertEqual(result['language'], 'en')
            self.assertEqual(self.post('/api/live/start', b'{"language":"en"}', **headers)['session'], token)
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post('/api/live/start', b'{"language":"ru"}', **headers)
            self.assertEqual(error.exception.code, 409)
            headers['X-Puente-Sequence'] = '0'
            first = self.post('/api/live/audio', wav(.4), **headers)
            retry = self.post('/api/live/audio', wav(.4), **headers)
            self.assertEqual(first['language'], 'en')
            self.assertEqual(first['updates'], retry['updates'])
            headers['X-Puente-Sequence'] = '1'
            self.assertTrue(self.post('/api/live/stop', **headers)['ended'])
        finally:
            self.engine.cancel(token)

    def test_http_rejects_unsupported_language_and_malformed_start(self):
        for path, body in [('/api/translate', b'{"text":"Hola","language":"es"}'),
                           ('/api/live/start', b'{"language":null}'),
                           ('/api/live/start', b'[]')]:
            with self.subTest(path=path, body=body), self.assertRaises(urllib.error.HTTPError) as error:
                self.post(path, body, **{'X-Puente-Session': str(uuid.uuid4())})
            self.assertEqual(error.exception.code, 400)

    def test_stream_order_retry_final_flush_and_conflicting_session(self):
        token = str(uuid.uuid4()); headers = {'X-Puente-Session': token}
        self.post('/api/live/start', **headers)
        self.assertEqual(self.post('/api/live/start', **headers)['session'], token)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post('/api/live/start', **{'X-Puente-Session': str(uuid.uuid4())})
        self.assertEqual(error.exception.code, 409)
        headers['X-Puente-Sequence'] = '0'
        first = self.post('/api/live/audio', wav(.4), **headers)
        retry = self.post('/api/live/audio', wav(.4), **headers)
        self.assertEqual(first['updates'], retry['updates'])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post('/api/live/audio', wav(.8), **headers)
        self.assertEqual(error.exception.code, 409)
        headers['X-Puente-Sequence'] = '1'
        self.assertTrue(self.post('/api/live/stop', **headers)['ended'])
        self.assertTrue(self.post('/api/live/stop', **headers)['ended'])

    def test_silence_does_not_hallucinate_or_grow_result_history(self):
        for language in ('ru', 'en'):
            with self.subTest(language=language):
                token = str(uuid.uuid4()); self.engine.start(token, language)
                for sequence in range(60):
                    self.assertEqual(self.engine.audio(token, sequence, wav(2))['updates'], [])
                self.assertEqual(self.engine.audio(token, 60)['updates'], [])
                self.assertIsNone(self.engine.session['stream'])

    def test_cancel_frees_only_the_owned_session(self):
        token = str(uuid.uuid4()); self.engine.start(token)
        self.engine.cancel(str(uuid.uuid4()))
        self.assertFalse(self.engine.session['ended'])
        self.engine.cancel(token)
        self.assertIsNone(self.engine.session['stream'])
        other = str(uuid.uuid4()); self.engine.start(other)
        self.engine.cancel(other)


class MissingModelsTests(unittest.TestCase):
    def test_unready_engine_has_actionable_error(self):
        engine = LocalEngine()
        with self.assertRaises(APIError) as error:
            engine.start(str(uuid.uuid4()))
        self.assertEqual(error.exception.status, 503)
