"""Explicit, one-time online provisioning. The application itself is offline."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from local_server import ollama_environment, ollama_request, CONFIG


def main():
    os.environ['HF_HUB_OFFLINE'] = '0'
    os.environ['TRANSFORMERS_OFFLINE'] = '0'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    from huggingface_hub import snapshot_download

    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    model_name = CONFIG['whisper_model']
    print(f'Descargando Whisper {model_name}...', flush=True)
    snapshot_download(
        f'Systran/faster-whisper-{model_name}',
        local_dir=ROOT / 'models' / 'whisper' / model_name,
        allow_patterns=['config.json', 'model.bin', 'tokenizer.json', 'vocabulary.*', 'preprocessor_config.json'],
    )
    process = None
    log_path = ROOT / '.runtime' / 'ollama-setup.log'
    with log_path.open('w', encoding='utf-8') as log:
        try:
            try:
                ollama_request('/api/tags', timeout=2)
            except (OSError, urllib.error.URLError):
                process = subprocess.Popen(
                    [str(ROOT / '.runtime' / 'ollama' / 'ollama.exe'), 'serve'],
                    env=ollama_environment(), stdout=log, stderr=log,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                for _ in range(90):
                    if process.poll() is not None:
                        raise RuntimeError(f'Ollama no pudo arrancar. Consulta {log_path}')
                    try:
                        ollama_request('/api/tags', timeout=2)
                        break
                    except (OSError, urllib.error.URLError):
                        time.sleep(1)
                else:
                    raise RuntimeError('Ollama no responde.')
            print(f"Descargando {CONFIG['text_model']} (varios GB)...", flush=True)
            request = urllib.request.Request(
                f"http://127.0.0.1:{CONFIG['ollama_port']}/api/pull",
                data=json.dumps({'model': CONFIG['text_model'], 'stream': True}).encode(),
                headers={'Content-Type': 'application/json'},
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=1800) as response:
                last = None
                for line in response:
                    status = json.loads(line)
                    if 'error' in status:
                        raise RuntimeError(status['error'])
                    total = status.get('total', 0)
                    percent = int(status.get('completed', 0) * 100 / total) if total else 0
                    marker = (status.get('status'), percent // 10)
                    if marker != last:
                        print(f"{status.get('status', '')} {percent if total else ''}", flush=True)
                        last = marker
        finally:
            if process:
                process.terminate()
                process.wait(timeout=30)


if __name__ == '__main__':
    main()
