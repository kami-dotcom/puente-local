$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDir
$pythonExe = Join-Path $projectDir '.venv-local\Scripts\python.exe'
$env:PYINSTALLER_CONFIG_DIR = Join-Path $projectDir '.runtime\pyinstaller-cache'
& $pythonExe -m PyInstaller --noconfirm PuenteLocal.spec
if ($LASTEXITCODE -ne 0) { throw 'No se pudo compilar Puente Local.' }
$destination = Join-Path $projectDir 'dist\Puente-Local-0.4.0'
Copy-Item -LiteralPath 'models\local' -Destination (Join-Path $destination 'models') -Recurse -Force
Copy-Item -LiteralPath 'LEEME-LOCAL.txt' -Destination $destination
Copy-Item -LiteralPath 'THIRD-PARTY.txt' -Destination $destination
& $pythonExe -c "from pathlib import Path; p=Path('dist/Puente-Local-0.4.0'); print('Portable MB:', round(sum(f.stat().st_size for f in p.rglob('*') if f.is_file())/1e6,1))"
