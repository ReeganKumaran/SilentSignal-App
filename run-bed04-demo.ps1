param(
    [string]$Python = (Join-Path $PSScriptRoot '.venv/Scripts/python.exe'),
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$Python = (Resolve-Path -LiteralPath $Python).Path
Push-Location $PSScriptRoot
try {
    $env:SIMULATE = '1'
    $env:MOCK_APIS = '1'
    $env:LIVE_BED = '04'
    $env:SERVER_HOST = '127.0.0.1'
    $env:SERVER_PORT = [string]$Port
    $env:SIM_SESSION = Join-Path $PSScriptRoot 'data/demo/bed04.jsonl'
    $env:SIM_SESSION_LOOP = '0'
    $env:SYNTHETIC_MODEL_PATH = Join-Path $PSScriptRoot 'data/models/synthetic-demo.joblib'
    $env:SILENTSIGNAL_DB_PATH = Join-Path $PSScriptRoot ('data/demo/replay-' + [Guid]::NewGuid().ToString('N') + '.db')

    if (!(Test-Path 'web/dist/index.html')) {
        npm.cmd --prefix web ci
        if ($LASTEXITCODE) { throw 'Dashboard dependencies could not be installed.' }
        npm.cmd --prefix web run build
        if ($LASTEXITCODE) { throw 'Dashboard build failed.' }
    }
    & $Python -m prepare_bed04_demo
    if ($LASTEXITCODE) { throw 'Unable to generate the Bed 04 replay.' }
    if (!(Test-Path -LiteralPath $env:SYNTHETIC_MODEL_PATH)) {
        & $Python -m train_synthetic_demo
        if ($LASTEXITCODE) { throw 'Unable to train the synthetic model.' }
    }
    & $Python -m silentsignal.server.app
} finally {
    Pop-Location
}
