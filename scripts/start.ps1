$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$portableExe = Join-Path $projectRoot 'dist\Puente-Local-0.4.0\Puente.exe'
if (Test-Path -LiteralPath $portableExe) {
    Start-Process -FilePath $portableExe -WindowStyle Hidden
    exit
}
$pythonExe = Join-Path $projectRoot '.venv-local\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    $pythonExe = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
}
if (Test-Path -LiteralPath $pythonExe) {
    & $pythonExe server.py --open
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 server.py --open
} else {
    throw 'Ejecuta scripts/setup_local.ps1 para preparar Puente Local, o abre el ejecutable portátil.'
}
