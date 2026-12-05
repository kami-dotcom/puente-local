param([string]$PythonPath = '')
$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDir

function Find-BasePython([string]$ExplicitPath) {
    if ($ExplicitPath) {
        if (-not (Test-Path -LiteralPath $ExplicitPath -PathType Leaf)) {
            throw 'No se encontró el ejecutable indicado en -PythonPath.'
        }
        return (Resolve-Path -LiteralPath $ExplicitPath).Path
    }
    $launcher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue
    if ($launcher) {
        $discoveredPath = & $launcher.Source -3 -c 'import sys; print(sys.executable)'
        if ($LASTEXITCODE -eq 0 -and $discoveredPath -and (Test-Path -LiteralPath $discoveredPath -PathType Leaf)) {
            return $discoveredPath.Trim()
        }
    }
    foreach ($name in @('python', 'python3')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue
        # Windows Store placeholder aliases can open an installer instead of Python.
        if ($command -and $command.Source -notlike '*\Microsoft\WindowsApps\*') {
            return $command.Source
        }
    }
    throw 'Instala Python 3.12 o posterior de 64 bits, o indica su ejecutable con -PythonPath.'
}

$pythonExe = Join-Path $projectDir '.venv-local\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    $basePython = Find-BasePython $PythonPath
    & $basePython -c 'import struct, sys; sys.exit(0 if sys.version_info >= (3, 12) and struct.calcsize("P") == 8 else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'Se necesita Python 3.12 o posterior de 64 bits para crear el entorno.' }
    & $basePython -m venv .venv-local
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el entorno local.' }
}
& $pythonExe -c 'import struct, sys; sys.exit(0 if sys.version_info >= (3, 12) and struct.calcsize("P") == 8 else 1)'
if ($LASTEXITCODE -ne 0) { throw 'El entorno .venv-local necesita Python 3.12 o posterior de 64 bits.' }
& $pythonExe -m pip install --disable-pip-version-check --retries 0 --only-binary=:all: -r requirements-local.txt
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar los motores locales.' }
& $pythonExe scripts/download_local_models.py
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron preparar los modelos.' }
