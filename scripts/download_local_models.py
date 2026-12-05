"""Download the local Russian/English speech and Spanish translation models."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.runtime' / 'local-downloads'
DESTINATION = ROOT / 'models' / 'local'
MODELS = [
    ('asr', 'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-streaming-t-one-russian-2025-09-08.tar.bz2'),
    ('asr-en', 'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-streaming-zipformer-en-2023-06-26.tar.bz2'),
    ('ru-en', 'https://argos-net.com/v1/translate-ru_en-1_9.argosmodel'),
    ('en-es', 'https://argos-net.com/v1/translate-en_es-1_0.argosmodel'),
]
# Use the official int8 configuration: int8 encoder/joiner and the small fp32
# decoder. Do not ship the redundant 250 MiB fp32 English encoder.
# Model card/license: https://huggingface.co/csukuangfj/sherpa-onnx-streaming-zipformer-en-2023-06-26
SELECTED_FILES = {
    'asr-en': {
        'encoder-epoch-99-avg-1-chunk-16-left-128.int8.onnx',
        'decoder-epoch-99-avg-1-chunk-16-left-128.onnx',
        'joiner-epoch-99-avg-1-chunk-16-left-128.int8.onnx',
        'tokens.txt',
        'README.md',
        'test_wavs/0.wav',
    },
}
ENGLISH_LICENSE_URL = 'https://www.apache.org/licenses/LICENSE-2.0.txt'


def download(url):
    target = CACHE / url.rsplit('/', 1)[-1]
    if target.exists():
        return target
    temporary = target.with_suffix(target.suffix + '.part')
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    print('Descargando ' + target.name, flush=True)
    with urllib.request.urlopen(request, timeout=60) as response, temporary.open('wb') as output:
        expected = int(response.headers.get('Content-Length', 0))
        size, checkpoint = 0, 0
        while block := response.read(1024 * 1024):
            size += len(block)
            if size > 600_000_000:
                raise ValueError('El archivo supera el tamaño permitido.')
            output.write(block)
            if size - checkpoint >= 32_000_000:
                print(f'  {size / 1e6:.0f} MB', flush=True)
                checkpoint = size
        if expected and size != expected:
            raise ValueError('Descarga incompleta; vuelve a ejecutar la preparación.')
    temporary.replace(target)
    return target


def extract(archive, folder, selected_files=None):
    folder.mkdir(parents=True, exist_ok=True)
    is_tar = archive.name.endswith('.tar.bz2')
    with tarfile.open(archive) if is_tar else zipfile.ZipFile(archive) as package:
        members = package.getmembers() if is_tar else package.infolist()
        total = 0
        for member in members:
            name = member.name if is_tar else member.filename
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
                raise ValueError('Ruta no válida en el modelo.')
            relative = Path(*path.parts[1:])
            if not relative.parts:
                continue
            if is_tar and (member.issym() or member.islnk() or member.isdev()):
                raise ValueError('Tipo de archivo no permitido.')
            directory = member.isdir() if is_tar else member.is_dir()
            if selected_files is not None and (directory or relative.as_posix() not in selected_files):
                continue
            target = folder / relative
            if directory:
                target.mkdir(parents=True, exist_ok=True)
                continue
            total += member.size if is_tar else member.file_size
            if total > 600_000_000:
                raise ValueError('Modelo descomprimido demasiado grande.')
            target.parent.mkdir(parents=True, exist_ok=True)
            with (package.extractfile(member) if is_tar else package.open(member)) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    report = []
    for name, url in MODELS:
        archive = download(url)
        destination = DESTINATION / name
        selected_files = SELECTED_FILES.get(name)
        missing_selected = selected_files and any(not (destination / path).is_file() for path in selected_files)
        if not (destination / '.installed').exists() or missing_selected:
            extract(archive, destination, selected_files)
            if selected_files and any(not (destination / path).is_file() for path in selected_files):
                raise ValueError(f'Faltan archivos requeridos del modelo {name}.')
            (destination / '.installed').write_text(url, encoding='utf-8')
        if name == 'asr-en':
            shutil.copyfile(download(ENGLISH_LICENSE_URL), destination / 'LICENSE')
        files = [item for item in destination.rglob('*') if item.is_file()]
        entry = {'name': name, 'source': url, 'download_bytes': archive.stat().st_size,
                 'installed_bytes': sum(item.stat().st_size for item in files),
                 'sha256': hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest()}
        if name == 'asr-en':
            entry.update(license='Apache-2.0', license_source=ENGLISH_LICENSE_URL,
                         model_card='https://huggingface.co/csukuangfj/sherpa-onnx-streaming-zipformer-en-2023-06-26')
        report.append(entry)
        print(f'{name}: {entry["installed_bytes"] / 1e6:.1f} MB instalados', flush=True)
    (DESTINATION / 'manifest.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('Modelos locales preparados.', flush=True)


if __name__ == '__main__':
    main()
