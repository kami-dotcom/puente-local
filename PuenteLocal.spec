from pathlib import Path
import ssl
import sys
from importlib.metadata import distribution
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

resources = [('web', 'web'), ('config.json', '.'), ('assets/puente.ico', 'assets')]
ca_policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
if ca_policy.exists():
    resources.append((str(ca_policy), '.'))
python_license = Path(sys.base_prefix) / 'LICENSE.txt'
if python_license.exists():
    resources.append((str(python_license), 'licenses/python'))
for name in ['sherpa-onnx', 'sherpa-onnx-core', 'ctranslate2', 'sentencepiece', 'numpy']:
    package = distribution(name)
    for item in package.files or []:
        if any(word in str(item).lower() for word in ['license', 'copying', 'notice']) and '.dist-info' in str(item):
            resources.append((str(package.locate_file(item)), 'licenses/' + name))

a = Analysis(['desktop.py'], pathex=[],
    binaries=collect_dynamic_libs('sherpa_onnx') + collect_dynamic_libs('ctranslate2'),
    datas=resources, hiddenimports=collect_submodules('sherpa_onnx') + ['sentencepiece', 'ctranslate2'],
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['torch', 'tensorflow', 'transformers', 'stanza'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Puente', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=False,
    disable_windowed_traceback=False, icon='assets/puente.ico')
collection = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Puente-Local-0.4.0')
