<#
.SYNOPSIS
  Development mode: FastAPI backend + Vite dev server (hot reload for the frontend).

.DESCRIPTION
  1. Checks the backend venv, backend\.env, PostgreSQL, Ollama and frontend packages.
  2. Starts the backend on http://127.0.0.1:8000 in the background (same console).
  3. Starts Vite on http://127.0.0.1:5173 in the foreground; it forwards /api/* to the backend.
  Ctrl+C stops both.

  The backend runs WITHOUT auto-reload by default (the reloader stalled on Windows):
  after changing backend code, press Ctrl+C and run .\dev.ps1 again, or use -Reload.

.EXAMPLE
  .\dev.ps1               # backend + Vite, open http://127.0.0.1:5173
  .\dev.ps1 -Reload       # backend with auto-reload (fastapi dev)
  .\dev.ps1 -Open         # also open the browser

  If scripts are blocked:  powershell -ExecutionPolicy Bypass -File .\dev.ps1
#>
[CmdletBinding()]
param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 5173,
    [string]$BindHost = "127.0.0.1",
    [switch]$Reload,
    [switch]$Open
)

$ErrorActionPreference = "Stop"
$Root     = $PSScriptRoot
$Backend  = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Fastapi  = Join-Path $Backend ".venv\Scripts\fastapi.exe"
$EnvFile  = Join-Path $Backend ".env"
$Vite     = Join-Path $Frontend "node_modules\vite\bin\vite.js"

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
        Stop-WithError "Port $port is already in use by $($proc.ProcessName) (PID $($busy.OwningProcess)). Stop it first."
    }
}

# ------------------------------------------------------------------ checks
Write-Step "Checking prerequisites"
if (-not (Test-Path $Fastapi)) { Stop-WithError "Backend venv not found. In backend\: python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt" }
if (-not (Test-Path $EnvFile)) { Stop-WithError "backend\.env not found. Copy backend\.env.example to backend\.env and fill it in." }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Stop-WithError "Node.js not found. Install Node.js and open a new terminal." }
Assert-PortFree $ApiPort
Assert-PortFree $WebPort
if ($WebPort -ne 5173 -or $ApiPort -ne 8000 -or $BindHost -ne "127.0.0.1") {
    Write-Warn "frontend\vite.config.ts is set for 127.0.0.1:5173 -> 127.0.0.1:8000. Update it if you change these."
}

$cfg = Get-DotEnv $EnvFile
$dbHost = if ($cfg.DB_HOST) { $cfg.DB_HOST } else { "127.0.0.1" }
$dbPort = if ($cfg.DB_PORT) { [int]$cfg.DB_PORT } else { 5433 }
if (-not (Test-TcpPort $dbHost $dbPort)) { Stop-WithError "PostgreSQL is not reachable on ${dbHost}:${dbPort}. Start the PostgreSQL service." }
Write-Host "    PostgreSQL ${dbHost}:${dbPort} OK"

$ollama = if ($cfg.OLLAMA_BASE_URL) { $cfg.OLLAMA_BASE_URL.TrimEnd("/") } else { "http://127.0.0.1:11434" }
try {
    $tags = Invoke-RestMethod "$ollama/api/tags" -TimeoutSec 3
    if ($cfg.OLLAMA_MODEL -and -not ($tags.models.name -contains $cfg.OLLAMA_MODEL)) { Write-Warn "Model '$($cfg.OLLAMA_MODEL)' is not pulled in Ollama. Run: ollama pull $($cfg.OLLAMA_MODEL)" }
    else { Write-Host "    Ollama $ollama OK" }
} catch { Write-Warn "Ollama is not reachable at $ollama. Chat answers will fail until Ollama runs." }

if (-not (Test-Path $Vite)) {
    Write-Step "Installing frontend packages (first run)"
    Push-Location $Frontend
    try {
        & npm.cmd install --no-fund --no-audit
        if ($LASTEXITCODE -ne 0) { Stop-WithError "npm install failed." }
    } finally { Pop-Location }
}

# ------------------------------------------------------------------ backend (background)
$mode = if ($Reload) { "dev" } else { "run" }
Write-Step "Starting backend (fastapi $mode) on http://${BindHost}:$ApiPort"
$env:SERVE_FRONTEND = "false"   # in dev the UI comes from Vite, not from an old build
$backendProc = Start-Process -FilePath $Fastapi -WorkingDirectory $Backend -NoNewWindow -PassThru `
    -ArgumentList @($mode, "app\main.py", "--host", $BindHost, "--port", "$ApiPort")

try {
    $deadline = (Get-Date).AddSeconds(60)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        if ($backendProc.HasExited) { Stop-WithError "Backend exited during start-up (see the output above)." }
        if (Test-TcpPort $BindHost $ApiPort) { $ready = $true; break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { Stop-WithError "Backend did not start within 60 s." }

    # -------------------------------------------------------------- frontend (foreground)
    $url = "http://${BindHost}:$WebPort"
    Write-Step "Starting Vite on $url   (backend docs: http://${BindHost}:$ApiPort/docs, Ctrl+C stops both)"
    if ($Open) { Start-Job -ScriptBlock { param($u) Start-Sleep 3; Start-Process $u } -ArgumentList $url | Out-Null }
    Push-Location $Frontend
    try {
        & node $Vite --host $BindHost --port $WebPort --strictPort
    } finally { Pop-Location }
} finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Write-Step "Stopping backend (PID $($backendProc.Id))"
        & taskkill.exe /PID $backendProc.Id /T /F | Out-Null
    }
}
