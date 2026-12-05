"""Run the finished app from a copy, without the development runtime on PATH."""
import json
import os
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
target = root / 'test-results' / 'portable-local-0.4.0'
shutil.copytree(root / 'dist' / 'Puente-Local-0.4.0', target, dirs_exist_ok=True)
environment = os.environ.copy()
for name in ('PYTHONPATH', 'PYTHONHOME', 'PUENTE_MODEL_DIR', 'PUENTE_DATA_DIR', 'GROQ_API_KEY'):
    environment.pop(name, None)
environment['PATH'] = str(Path(os.environ['SystemRoot']) / 'System32')
report = target.parent / 'portable-local-0.4.0-report.json'
result = subprocess.run([str(target / 'Puente.exe'), '--self-test', str(report)],
                        cwd=target, env=environment, timeout=90)
print(report.read_text(encoding='utf-8').encode('ascii', 'backslashreplace').decode())
if result.returncode:
    raise SystemExit(result.returncode)
assert json.loads(report.read_text(encoding='utf-8'))['ok']
