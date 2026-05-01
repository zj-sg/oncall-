param(
    [string]$EnvPath = "$PSScriptRoot\.conda"
)

$ErrorActionPreference = "Stop"

$projectRoot = $PSScriptRoot
$condaPython = "D:\anaconda\python.exe"
$pkgsDir = Join-Path $projectRoot ".conda-pkgs"

if (-not (Test-Path $condaPython)) {
    throw "Anaconda Python not found: $condaPython"
}

New-Item -ItemType Directory -Force -Path $pkgsDir | Out-Null

if ((Test-Path $EnvPath) -and -not (Test-Path (Join-Path $EnvPath "python.exe"))) {
    throw "Found an incomplete environment at $EnvPath. Remove it first, then rerun this script."
}

# On this machine, these environment variables avoid Conda notices/CUDA detection issues.
$env:CONDA_OVERRIDE_CUDA = " "
$env:CONDA_NUMBER_CHANNEL_NOTICES = "0"
$env:CONDA_PKGS_DIRS = $pkgsDir

Write-Host "Creating Conda env at: $EnvPath" -ForegroundColor Cyan
& $condaPython -m conda create --solver classic -p $EnvPath python=3.13 pip -y

$envPython = Join-Path $EnvPath "python.exe"
if (-not (Test-Path $envPython)) {
    throw "Conda environment creation failed, missing: $envPython"
}

Write-Host "Installing project dependencies..." -ForegroundColor Cyan
& $envPython -m pip install --upgrade pip
& $envPython -m pip install -e $projectRoot

Write-Host ""
Write-Host "Conda environment is ready." -ForegroundColor Green
Write-Host "Activate with:" -ForegroundColor Yellow
Write-Host "conda activate `"$EnvPath`""
Write-Host ""
Write-Host "Start supporting services:" -ForegroundColor Yellow
Write-Host "docker compose -f vector-database.yml up -d"
Write-Host ""
Write-Host "Start the API:" -ForegroundColor Yellow
Write-Host "$envPython -m uvicorn app.main:app --host 0.0.0.0 --port 8080"
