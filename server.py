"""Puente local edition. HTTP server bound only to this computer."""
import argparse
import io
import json
import socket
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from groq_client import APIError, GroqClient, Usage
from runtime_paths import RESOURCE_ROOT, data_directory
from local_engine import LocalEngine
from languages import validate_language

ROOT = RESOURCE_ROOT
APP_ID = 'puente-local'
VERSION = '0.4.0'
CONFIG = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
CLIENT = GroqClient(CONFIG, Usage(data_directory() / 'usage.json'))
LOCK = threading.Lock()
LOCAL = LocalEngine()
STATIC = {'/': ('index.html', 'text/html'), '/styles.css': ('styles.css', 'text/css'),
          '/app.js': ('local-app.js', 'text/javascript'), '/audio.js': ('audio.js', 'text/javascript'),
          '/capture-worklet.js': ('capture-worklet.js', 'text/javascript'),
          '/pacing.js': ('pacing.js', 'text/javascript'),
          '/local-live.js': ('local-live.js', 'text/javascript')}


def validate_audio(body):
    try:
        with wave.open(io.BytesIO(body), 'rb') as audio:
            frames = audio.getnframes()
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2 or audio.getframerate() != 16000 or audio.getcomptype() != 'NONE':
                raise ValueError('Se necesita audio WAV PCM mono de 16 kHz y 16 bits.')
            if not 1600 <= frames <= 16_000 * 31:
                raise ValueError('El fragmento debe durar entre 0,1 y 31 segundos.')
            if len(audio.readframes(frames)) != frames * 2:
                raise ValueError('El audio está incompleto.')
            return frames / 16000
    except (wave.Error, EOFError) as error:
        raise ValueError('Archivo WAV no válido.') from error


def validate_text(payload):
    if not isinstance(payload, dict):
        raise ValueError('Solicitud no válida.')
    text, topic, history = payload.get('text', ''), payload.get('topic', ''), payload.get('history', [])
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 3000:
        raise ValueError('El texto debe tener entre 1 y 3000 caracteres.')
    if not isinstance(topic, str) or len(topic) > 400:
        raise ValueError('El contexto admite hasta 400 caracteres.')
    if not isinstance(history, list) or len(history) > 6 or any(not isinstance(item, str) or len(item) > 3000 for item in history):
        raise ValueError('Historial no válido.')
    return text, topic, history


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def trusted(self, mutation=False):
        hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        origin = self.headers.get('Origin')
        return (self.headers.get('Host') in hosts
                and (origin is None or origin in {f'http://{host}' for host in hosts})
                and self.headers.get('Sec-Fetch-Site') != 'cross-site'
                and (not mutation or self.headers.get('X-Puente-Client') == '1'))

    def send(self, status, content, mime='application/json'):
        body = json.dumps(content, ensure_ascii=False).encode() if isinstance(content, dict) else content
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionError):
            pass

    def do_GET(self):
        if not self.trusted():
            return self.send(403, {'error': 'Solo se admite acceso desde este equipo.'})
        if self.path == '/api/status':
            return self.send(200, {
                'app_id': APP_ID, 'version': VERSION,
                'provider': 'Local', 'local': LOCAL.status(), 'has_key': bool(CLIENT.key), 'verified': CLIENT.verified,
                'speech_model': CONFIG['api_speech_model'], 'text_model': CONFIG['api_text_model'],
                'usage': CLIENT.usage.snapshot(), 'token_budget': CONFIG['daily_token_budget'],
            })
        if self.path in STATIC:
            filename, mime = STATIC[self.path]
            return self.send(200, (ROOT / 'web' / filename).read_bytes(), mime)
        return self.send(404, {'error': 'No encontrado.'})

    def do_POST(self):
        if not self.trusted(mutation=True):
            return self.send(403, {'error': 'Origen no autorizado.'})
        local_route = self.path in ('/api/live/start', '/api/live/audio', '/api/live/stop', '/api/live/cancel', '/api/translate')
        if not local_route and self.path not in ('/api/connect', '/api/disconnect', '/api/suggest'):
            return self.send(404, {'error': 'No encontrado.'})
        acquired = False
        lock = LOCAL.lock if local_route else LOCK
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1_100_000:
                return self.send(413, {'error': 'Solicitud vacía o demasiado grande.'})
            self.connection.settimeout(15)
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError('Solicitud incompleta.')
            acquired = lock.acquire(blocking=False)
            if not acquired:
                raise APIError('Hay otra solicitud en proceso. Espera antes de reintentar.', 429)
            started = time.perf_counter()
            if local_route:
                LOCAL.ready()
                token = self.headers.get('X-Puente-Session', '')
                if self.path == '/api/live/start':
                    payload = json.loads(body)
                    if not isinstance(payload, dict):
                        raise ValueError('Solicitud no válida.')
                    result = LOCAL.start(token, validate_language(payload.get('language', 'ru')))
                elif self.path == '/api/live/cancel':
                    result = LOCAL.cancel(token)
                elif self.path == '/api/translate':
                    payload = json.loads(body)
                    text = validate_text(payload)[0]
                    language = validate_language(payload.get('language', 'ru'))
                    result = {'translation': LOCAL.translate(text, language), 'language': language}
                else:
                    sequence = int(self.headers.get('X-Puente-Sequence', '-1'))
                    if self.path == '/api/live/audio':
                        # Browser pads only a tiny final tail to the WAV minimum.
                        validate_audio(body)
                    result = LOCAL.audio(token, sequence, body if self.path == '/api/live/audio' else None)
            elif self.path == '/api/connect':
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ValueError('Solicitud no válida.')
                if payload.get('key'):
                    CLIENT.set_key(payload['key'])
                result = CLIENT.verify()
            elif self.path == '/api/disconnect':
                CLIENT.key, CLIENT.verified = '', False
                result = {'disconnected': True}
            else:
                if not CLIENT.verified:
                    raise APIError('Conecta y verifica tu clave de Groq antes de empezar.', 401)
                payload = json.loads(body)
                text, topic, history = validate_text(payload)
                result = CLIENT.analyze(text, topic, history, validate_language(payload.get('language', 'ru')))
            return self.send(200, {**result, 'processing_ms': round((time.perf_counter() - started) * 1000), 'usage': CLIENT.usage.snapshot()})
        except APIError as error:
            return self.send(error.status, {'error': str(error), 'retry_after': error.retry_after})
        except (ValueError, UnicodeError) as error:
            return self.send(400, {'error': str(error)})
        except Exception:
            return self.send(500, {'error': 'No se pudo completar la solicitud. No se ha guardado el audio.'})
        finally:
            if acquired:
                lock.release()


class LocalHTTPServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can bind a second process to an occupied port and
    # route requests to the wrong version. Claim this listening socket exclusively.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(port):
    server = LocalHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    LOCAL.start_loading()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--key-prompt', action='store_true')
    args = parser.parse_args()
    if args.key_prompt:
        import getpass
        CLIENT.set_key(getpass.getpass('Clave Groq (oculta): '))
        try:
            print(CLIENT.verify()['message'], flush=True)
        except APIError as error:
            print(str(error), flush=True)
    server = make_server(CONFIG['port'])
    url = f"http://127.0.0.1:{CONFIG['port']}"
    print(f'Puente: {url}\nMotor: Local. Ctrl+C para cerrar.', flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        CLIENT.key = ''
        server.server_close()


if __name__ == '__main__':
    main()
