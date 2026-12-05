import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from unittest.mock import patch

import server
from groq_client import APIError, GroqClient, Usage, validate_analysis
from languages import validate_language


def wav(seconds=1, rate=16000):
    target = io.BytesIO()
    with wave.open(target, 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(rate)
        output.writeframes(b'\0\0' * int(seconds * rate))
    return target.getvalue()


class ValidationTests(unittest.TestCase):
    def test_only_supported_source_languages_are_accepted(self):
        for value in ('ru', 'en'):
            self.assertEqual(validate_language(value), value)
        for value in (None, '', 'es', 'EN', [], {'language': 'en'}):
            with self.assertRaises(ValueError):
                validate_language(value)

    def test_audio_duration_and_format(self):
        self.assertEqual(server.validate_audio(wav(20)), 20)
        for data in (b'not audio', wav(32), wav(1, 44100), wav()[:-30]):
            with self.assertRaises(ValueError):
                server.validate_audio(data)

    def test_text_bounds(self):
        for payload in ({'text': ''}, {'text': 'x', 'history': ['x'] * 7}, {'text': 'x', 'topic': 'x' * 401}, []):
            with self.assertRaises(ValueError):
                server.validate_text(payload)

    def test_model_validation_and_no_old_answers(self):
        result = {'translation': 'Hola', 'is_question': False, 'question_es': 'Antigua', 'needs_context': True, 'answers': []}
        self.assertEqual(validate_analysis(result)['question_es'], '')
        with self.assertRaises(ValueError):
            validate_analysis({**result, 'is_question': 'false'})


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.usage = Usage(Path(self.temp.name) / 'usage.json')
        self.client = GroqClient(server.CONFIG, self.usage)
        self.client.set_key('fake-test-key-not-a-real-secret')

    def test_usage_survives_restart_and_utc_reset(self):
        self.usage.add(tokens=345)
        self.assertEqual(Usage(self.usage.path).snapshot()['tokens'], 345)
        self.usage.data['date'] = '2000-01-01'
        self.assertEqual(self.usage.snapshot()['tokens'], 0)

    def test_http_errors_do_not_disclose_upstream_body_or_key(self):
        error = urllib.error.HTTPError('https://api.groq.com', 401, 'secret upstream', {}, io.BytesIO(b'sensitive content'))
        with patch.object(self.client.opener, 'open', side_effect=error):
            with self.assertRaises(APIError) as raised:
                self.client.verify()
        self.assertEqual(raised.exception.status, 401)
        self.assertNotIn('secret', str(raised.exception))
        self.assertNotIn('sensitive', str(raised.exception))

    def test_quota_stops_before_sending(self):
        self.usage.add(tokens=180000)
        with patch.object(self.client, 'request') as mocked:
            with self.assertRaises(APIError):
                self.client.analyze('Привет', '', [])
            mocked.assert_not_called()

    def test_translation_keeps_bounded_context_and_counts_even_bad_output(self):
        response = {'choices': [{'finish_reason': 'length', 'message': {'content': '{}'}}], 'usage': {'total_tokens': 123}}
        with patch.object(self.client, 'request', return_value=response) as mocked:
            with self.assertRaises(APIError):
                self.client.analyze('Привет', '', ['x' * 2000])
        payload = json.loads(mocked.call_args.args[1])
        self.assertEqual(len(json.loads(payload['messages'][1]['content'])['recent_context']), 700)
        self.assertEqual(self.usage.snapshot()['tokens'], 123)

    def test_multipart_preserves_audio_and_language(self):
        audio = wav()
        with patch.object(self.client, 'request', return_value={'text': 'Привет'}) as mocked:
            self.assertEqual(self.client.transcribe(audio, 1)['text'], 'Привет')
        body = mocked.call_args.args[1]
        self.assertIn(audio, body)
        self.assertIn(b'name="language"\r\n\r\nru', body)

    def test_suggestions_use_selected_language_and_neutral_answer_field(self):
        analysis = {'translation': '¿Puedes explicar esto?', 'is_question': True,
                    'question_es': '¿Puedes explicar esto?', 'needs_context': True,
                    'answers': [{'kind': 'Aclaración', 'source': 'Which part?', 'es': '¿Qué parte?'}]}
        response = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(analysis)}}]}
        for language, name in [('ru', 'Russian'), ('en', 'English')]:
            with self.subTest(language=language), patch.object(self.client, 'request', return_value=response) as mocked:
                result = self.client.analyze('Can you explain this?', '', [], language)
                payload = json.loads(mocked.call_args.args[1])
                self.assertIn(f'natural {name} (source)', payload['messages'][0]['content'])
                self.assertEqual(result['language'], language)
                self.assertEqual(result['answers'][0]['source'], 'Which part?')
                properties = payload['response_format']['json_schema']['schema']['properties']['answers']['items']['properties']
                self.assertIn('source', properties)
                self.assertNotIn('ru', properties)

    def test_unsupported_suggestion_language_does_not_contact_cloud(self):
        with patch.object(self.client, 'request') as request:
            with self.assertRaises(ValueError):
                self.client.analyze('Hello', '', [], 'es')
            request.assert_not_called()


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()

    def test_private_files_never_served(self):
        for path in ('/config.json', '/.runtime/usage.json', '/../server.py'):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.opener.open(self.base + path)
            self.assertEqual(raised.exception.code, 404)

    def test_host_and_origin_guards(self):
        for headers in ({'Host': 'evil.example'}, {'Origin': 'https://evil.example', 'X-Puente-Client': '1'}, {}):
            request = urllib.request.Request(self.base + '/api/connect', data=b'{}', headers=headers)
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.opener.open(request)
            self.assertEqual(raised.exception.code, 403)

    def test_status_never_exposes_key(self):
        with patch.object(server.CLIENT, 'key', 'private-test-value'):
            with self.opener.open(self.base + '/api/status') as response:
                body = response.read()
        self.assertNotIn(b'private-test-value', body)
        self.assertTrue(json.loads(body)['has_key'])


if __name__ == '__main__':
    unittest.main()
