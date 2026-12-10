<#
.SYNOPSIS
  Run Knowledge Assistant as ONE server: FastAPI serves the API and the built React app.

.DESCRIPTION
  1. Checks the backend venv, backend\.env, PostgreSQL and Ollama.
  2. Builds the frontend (frontend\dist) when it is missing or older than the sources.
  3. Starts FastAPI (no auto-reload) on http://127.0.0.1:8000 - the app and the API (/api/...).
  Stop it with Ctrl+C.

.EXAMPLE
  .\run.ps1               # build if needed, then serve http://127.0.0.1:8000
  .\run.ps1 -Build        # force a fresh frontend build
  .\run.ps1 -SkipBuild    # serve the existing build as it is
  .\run.ps1 -Open         # also open the browser

  If scripts are blocked:  powershell -ExecutionPolicy Bypass -File .\run.ps1
#>
[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string]$BindHost = "127.0.0.1",
    [switch]$Build,
    [switch]$SkipBuild,
    [switch]$Open
)

$ErrorActionPreference = "Stop"
$Root     = $PSScriptRoot
$Backend  = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Fastapi  = Join-Path $Backend ".venv\Scripts\fastapi.exe"
$EnvFile  = Join-Path $Backend ".env"
$Dist     = Join-Path $Frontend "dist\index.html"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Warn($msg) { Write-Host "    WARNING: $msg" -ForegroundColor Yellow }
function Stop-WithError($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

function Get-DotEnv([string]$path) {
    $values = @{}
    foreach ($line in Get-Content $path) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') { $values[$Matches[1].ToUpper()] = $Matches[2].Trim('"', "'") }
    }
    return $values
}

function Test-TcpPort([string]$hostName, [int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { return $client.ConnectAsync($hostName, $port).Wait(2000) } catch { return $false } finally { $client.Dispose() }
}

function Assert-PortFree([int]$port) {
    $busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($busy) {
        $proc = Get-Process -Id $busy.OwningProcess -ErrorAction SilentlyContinue
        Stop-WithError "Port $port is already in use by $($proc.ProcessName) (PID $($busy.OwningProcess)). Stop it first, or use -Port."
    }
}

function Test-FrontendStale {
    if (-not (Test-Path $Dist)) { return $true }
    $built = (Get-Item $Dist).LastWriteTime
    $sources = @(Get-ChildItem (Join-Path $Frontend "src") -Recurse -File) +
               @("index.html", "package.json", "vite.config.ts", "tsconfig.json" |
                 ForEach-Object { Join-Path $Frontend $_ } | Where-Object { Test-Path $_ } | Get-Item)
    return [bool]($sources | Where-Object { $_.LastWriteTime -gt $built } | Select-Object -First 1)
}

# ------------------------------------------------------------------ checks
Write-Step "Checking prerequisites"
if (-not (Test-Path $Fastapi)) { Stop-WithError "Backend venv not found. In backend\: python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt" }
if (-not (Test-Path $EnvFile)) { Stop-WithError "backend\.env not found. Copy backend\.env.example to backend\.env and fill it in." }
Assert-PortFree $Port

$cfg = Get-DotEnv $EnvFile
$dbHost = if ($cfg.DB_HOST) { $cfg.DB_HOST } else { "127.0.0.1" }
$dbPort = if ($cfg.DB_PORT) { [int]$cfg.DB_PORT } else { 5433 }
if (-not (Test-TcpPort $dbHost $dbPort)) { Stop-WithError "PostgreSQL is not reachable on ${dbHost}:${dbPort}. Start the PostgreSQL service." }
Write-Host "    PostgreSQL ${dbHost}:${dbPort} OK"

$ollama = if ($cfg.OLLAMA_BASE_URL) { $cfg.OLLAMA_BASE_URL.TrimEnd("/") } else { "http://127.0.0.1:11434" }
try {
    $tags = Invoke-RestMethod "$ollama/api/tags" -TimeoutSec 3
    $model = if ($cfg.OLLAMA_MODEL) { $cfg.OLLAMA_MODEL } else { "(default)" }
    if ($cfg.OLLAMA_MODEL -and -not ($tags.models.name -contains $cfg.OLLAMA_MODEL)) { Write-Warn "Model '$model' is not pulled in Ollama. Run: ollama pull $model" }
    else { Write-Host "    Ollama $ollama OK (model $model)" }
} catch { Write-Warn "Ollama is not reachable at $ollama. The app starts, but chat answers will fail until Ollama runs." }

# ------------------------------------------------------------------ frontend build
if ($SkipBuild) {
    if (-not (Test-Path $Dist)) { Stop-WithError "-SkipBuild given, but frontend\dist does not exist. Run without -SkipBuild once." }
    Write-Step "Using the existing frontend build"
} elseif ($Build -or (Test-FrontendStale)) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { Stop-WithError "npm not found. Install Node.js, or run with -SkipBuild if frontend\dist exists." }
    Push-Location $Frontend
    try {
        if (-not (Test-Path "node_modules")) {
            Write-Step "Installing frontend packages (first run)"
            & npm.cmd install --no-fund --no-audit
            if ($LASTEXITCODE -ne 0) { Stop-WithError "npm install failed." }
        }
        Write-Step "Building the frontend"
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Frontend build failed (see above)." }
    } finally { Pop-Location }
} else {
    Write-Step "Frontend build is up to date"
}

# ------------------------------------------------------------------ serve
$url = "http://${BindHost}:$Port"
Write-Step "Starting Knowledge Assistant on $url   (API docs: $url/docs, Ctrl+C to stop)"
$env:SERVE_FRONTEND = "true"
if ($Open) { Start-Job -ScriptBlock { param($u) Start-Sleep 4; Start-Process $u } -ArgumentList $url | Out-Null }

Push-Location $Backend
try {
    & $Fastapi run app\main.py --host $BindHost --port $Port
} finally {
    Pop-Location
}
