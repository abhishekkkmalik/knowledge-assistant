<#
.SYNOPSIS
  One-time setup of Knowledge Assistant on a new Windows machine. Safe to run again.

.DESCRIPTION
  Needs Python 3.12, Node.js, PostgreSQL and Ollama installed first (check with check-machine.ps1).
  1. backend\.env: created from backend\.env.example if missing, with the PostgreSQL port found on
     this machine and a random password for the app's own database login. An existing .env is kept.
  2. backend\.venv: created (or re-created if it was copied from another folder or machine), then
     the tested package versions are installed (backend\requirements.lock.txt).
  3. Database: asks for the PostgreSQL admin ('postgres') password once, without saving it, and
     creates the app login, the app database, the tests' database and the tables.
  4. Web app: installs its packages and builds it (frontend\dist).
  Then start the app with .\run.ps1.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\setup.ps1
  powershell -ExecutionPolicy Bypass -File .\setup.ps1 -DbPort 5432     # if the port can't be found
#>
[CmdletBinding()]
param(
    [int]$DbPort = 0,
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$Root     = $PSScriptRoot
$Backend  = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$EnvFile  = Join-Path $Backend ".env"
$Example  = Join-Path $Backend ".env.example"
$Venv     = Join-Path $Backend ".venv"
$VenvPy   = Join-Path $Venv "Scripts\python.exe"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg) { Write-Host "    $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "    WARNING: $msg" -ForegroundColor Yellow }
function Stop-WithError($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# Pick up programs installed after this window was opened (PATH is read when a window opens).
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")

function Find-Python312 {
    foreach ($candidate in @(@("py", "-3.12"), @("python"))) {
        $exe = $candidate[0]
        $rest = @($candidate | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try { $v = & $exe @rest --version 2>&1 } catch { continue }
        if ("$v" -match "Python 3\.12") { return ,$candidate }
    }
    return $null
}

function Find-PostgresPort {
    $pids = @(Get-Process -Name "postgres" -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
    if (-not $pids.Count) { return 0 }
    $ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $pids -contains $_.OwningProcess } | ForEach-Object { $_.LocalPort } | Sort-Object -Unique)
    if ($ports.Count -eq 1) { return [int]$ports[0] }
    if ($ports -contains 5432) { return 5432 }
    if ($ports.Count) { return [int]$ports[0] }
    return 0
}

function New-Password {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return (($bytes | ForEach-Object { $_.ToString("x2") }) -join "")
}

function Write-Utf8NoBom([string]$path, [string]$text) {
    [IO.File]::WriteAllText($path, $text, (New-Object Text.UTF8Encoding $false))
}

# ------------------------------------------------------------------ 0. prerequisites
Write-Step "Checking prerequisites"
$python = Find-Python312
if (-not $python) { Stop-WithError "Python 3.12 not found. Install it from python.org (tick 'Add python.exe to PATH'), then open a new PowerShell window." }
Write-Ok "Python 3.12: $($python -join ' ')"
if (-not (Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue)) {
    Stop-WithError "No PostgreSQL service found. Install PostgreSQL first (see README, step 2)."
}

# ------------------------------------------------------------------ 1. settings
Write-Step "Settings (backend\.env)"
if (Test-Path $EnvFile) {
    Write-Ok "backend\.env exists; keeping it as it is"
} else {
    if ($DbPort -eq 0) { $DbPort = Find-PostgresPort }
    if ($DbPort -eq 0) { Stop-WithError "Couldn't find the port PostgreSQL listens on. Start the PostgreSQL service, or pass it: .\setup.ps1 -DbPort 5432" }
    $text = [IO.File]::ReadAllText($Example)
    $text = $text -replace "(?m)^DB_PORT=.*$", "DB_PORT=$DbPort"
    $text = $text -replace "(?m)^DB_PASSWORD=.*$", "DB_PASSWORD=$(New-Password)"
    Write-Utf8NoBom $EnvFile $text
    Write-Ok "Created backend\.env (PostgreSQL port $DbPort, a new random password for the app's database login)"
}

# ------------------------------------------------------------------ 2. Python environment
Write-Step "Python environment (backend\.venv)"
$cfg = Join-Path $Venv "pyvenv.cfg"
if ((Test-Path $cfg) -and -not ((Get-Content $cfg -Raw) -match [regex]::Escape($Venv))) {
    # a venv records its own folder; one copied from elsewhere doesn't work here
    Write-Warn "backend\.venv was made in another folder or on another machine; re-creating it"
    Remove-Item -Recurse -Force $Venv
}
if (-not (Test-Path $VenvPy)) {
    $exe = $python[0]; $rest = @($python | Select-Object -Skip 1)
    & $exe @rest -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Stop-WithError "Couldn't create backend\.venv." }
    Write-Ok "Created backend\.venv"
}
Write-Host "    Installing packages (the first time takes a few minutes)..."
& $VenvPy -m pip install --quiet --disable-pip-version-check -r (Join-Path $Backend "requirements.lock.txt")
if ($LASTEXITCODE -ne 0) { Stop-WithError "Installing the Python packages failed (see above)." }
Write-Ok "Packages installed"

# ------------------------------------------------------------------ 3. database
Write-Step "Database"
Write-Host "    You'll be asked for the PostgreSQL 'postgres' password (set when PostgreSQL was installed)."
Write-Host "    It's used only now, to create the app's database and login, and isn't saved."
Push-Location $Backend
try {
    & $VenvPy scripts\init_db.py
    if ($LASTEXITCODE -ne 0) { Stop-WithError "Database setup failed (see above)." }
} finally { Pop-Location }

# ------------------------------------------------------------------ 4. web app
if ($SkipFrontend) {
    Write-Step "Web app: skipped (-SkipFrontend); run.ps1 builds it on first start"
} elseif (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    Write-Warn "npm not found, so the web app wasn't built. Install Node.js, then run setup.ps1 again (or run.ps1, which builds it)."
} else {
    Write-Step "Web app (frontend)"
    Push-Location $Frontend
    try {
        & npm.cmd ci --no-fund --no-audit --loglevel=error
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Installing the web app's packages failed (see above)." }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Building the web app failed (see above)." }
    } finally { Pop-Location }
    Write-Ok "Built frontend\dist"
}

# ------------------------------------------------------------------ done
Write-Host ""
Write-Host "Setup finished." -ForegroundColor Green
$models = $null
try { $models = (Invoke-RestMethod "http://127.0.0.1:11434/api/tags" -TimeoutSec 3).models | ForEach-Object { $_.name } } catch {}
if (-not $models) { Write-Warn "Ollama isn't running. Start it from the Start menu before using the app." }
elseif (-not ($models -contains "gpt-oss:20b")) { Write-Warn "The model isn't downloaded yet. Run: ollama pull gpt-oss:20b" }
Write-Host "Start the app with:  powershell -ExecutionPolicy Bypass -File .\run.ps1 -Open"
