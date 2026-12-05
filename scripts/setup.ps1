param([string]$PythonPath = '')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$runtimePath = Join-Path $projectRoot '.runtime'
New-Item -ItemType Directory -Path $runtimePath -Force | Out-Null

function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Fallo al ejecutar $Executable (codigo $LASTEXITCODE)." }
}

if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    if (-not $PythonPath) {
        $bundledPython = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
        if (Test-Path -LiteralPath $bundledPython) { $PythonPath = $bundledPython }
        elseif (Get-Command py -ErrorAction SilentlyContinue) { $PythonPath = (& py -3 -c 'import sys; print(sys.executable)') }
        else { throw 'Se necesita Python 3.10 o posterior. Ejecuta este script con -PythonPath ruta\python.exe.' }
    }
    Invoke-Checked $PythonPath @('-m', 'venv', '.venv')
}
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
Invoke-Checked $pythonExe @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements.txt')

$ollamaPath = Join-Path $runtimePath 'ollama'
if (-not (Test-Path -LiteralPath (Join-Path $ollamaPath '.installed'))) {
    Write-Output 'Descargando Ollama portable desde su repositorio oficial...'
    $release = Invoke-RestMethod -Uri 'https://api.github.com/repos/ollama/ollama/releases/latest'
    $asset = $release.assets | Where-Object { $_.name -eq 'ollama-windows-amd64.zip' } | Select-Object -First 1
    if (-not $asset) { throw 'No se encontro el archivo portable oficial de Ollama.' }
    $archive = Join-Path $runtimePath $asset.name
    Invoke-Checked 'curl.exe' @('--fail', '--location', '--retry', '3', '--continue-at', '-', '--output', $archive, $asset.browser_download_url)
    if ($asset.digest -and $asset.digest.StartsWith('sha256:')) {
        $expected = $asset.digest.Substring(7)
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) { throw 'La verificacion SHA256 de Ollama ha fallado.' }
    }
    Write-Output 'Extrayendo Ollama...'
    Expand-Archive -LiteralPath $archive -DestinationPath $ollamaPath -Force
    Set-Content -LiteralPath (Join-Path $ollamaPath '.installed') -Value $release.tag_name
}

Invoke-Checked $pythonExe @('scripts\download_models.py')
Write-Output 'Preparacion terminada. Abre Iniciar Puente.cmd.'
