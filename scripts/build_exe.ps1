$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDir
$pythonExe = Join-Path $projectDir '.venv\Scripts\python.exe'
$env:PYINSTALLER_CONFIG_DIR = Join-Path $projectDir '.runtime\pyinstaller-cache'
& $pythonExe scripts/make_icon.py
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el icono.' }
& $pythonExe -m PyInstaller --noconfirm Puente.spec
if ($LASTEXITCODE -ne 0) { throw 'No se pudo compilar Puente.exe.' }
$exeName = if ($env:PUENTE_DEBUG_BUILD -eq '1') { 'Puente-0.2.0-debug.exe' } else { 'Puente-0.2.0.exe' }
Get-Item -LiteralPath (Join-Path $projectDir "dist\$exeName") | Select-Object FullName, Length
