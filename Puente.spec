# Build with: .venv\Scripts\python.exe -m PyInstaller --noconfirm Puente.spec
import os
from pathlib import Path
import ssl
import sys
debug_build = os.environ.get('PUENTE_DEBUG_BUILD') == '1'
release_name = 'Puente-0.2.0'
resource_files = [('web', 'web'), ('config.json', '.'), ('assets/puente.ico', 'assets')]
# This Python distribution loads this CA policy alongside ssl.py. Preserve it
# in the bundle so HTTPS starts with the same certificate checks as development.
ca_policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
if ca_policy.exists():
    resource_files.append((str(ca_policy), '.'))
python_license = Path(sys.base_prefix) / 'LICENSE.txt'
if python_license.exists():
    resource_files.append((str(python_license), 'licenses/python'))
a = Analysis(
    ['desktop.py'],
    pathex=[],
    binaries=[],
    datas=resource_files,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name=release_name + ('-debug' if debug_build else ''), debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, console=debug_build, disable_windowed_traceback=False,
    icon='assets/puente.ico',
)
