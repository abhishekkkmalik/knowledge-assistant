<#
.SYNOPSIS
  Check whether this Windows machine can run Knowledge Assistant. Changes nothing.

.DESCRIPTION
  Reports the hardware (RAM, GPU, disk) and the software the app needs (Python 3.12,
  Node.js, PostgreSQL, Ollama and its model), each as OK / WARN / MISSING, with what to do.
  Run it before installing, and again after installing, on the machine that will run the app.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\check-machine.ps1
#>
$ErrorActionPreference = "Continue"
$Root = $PSScriptRoot
$script:problems = 0

function Show([string]$state, [string]$what, [string]$detail) {
    $color = @{ "OK" = "Green"; "WARN" = "Yellow"; "MISSING" = "Red"; "INFO" = "Gray" }[$state]
    if ($state -eq "MISSING") { $script:problems++ }
    Write-Host ("  {0,-8} {1,-14} {2}" -f $state, $what, $detail) -ForegroundColor $color
}

function Get-Version([string]$exe, [string[]]$arguments) {
    try {
        $out = & $exe @arguments 2>&1 | Select-Object -First 1
        if ($LASTEXITCODE -eq 0 -or $out) { return "$out".Trim() }
    } catch {}
    return $null
}

Write-Host ""
Write-Host "Knowledge Assistant - machine check (read-only)" -ForegroundColor Cyan
Write-Host ""
Write-Host "Hardware" -ForegroundColor Cyan

# ---------------------------------------------------------------- hardware
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
Show "INFO" "Windows" "$($os.Caption) ($($os.Version))"
Show "INFO" "CPU" "$($cpu.Name.Trim()), $($cpu.NumberOfLogicalProcessors) threads"

$vramGb = 0
$gpuName = $null
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if ($smi) {
    $line = & nvidia-smi.exe --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1
    if ($line) {
        $parts = $line.Split(",")
        $gpuName = $parts[0].Trim()
        $vramGb = [math]::Round([double]$parts[1].Trim() / 1024)
    }
}
if ($gpuName) {
    Show "OK" "GPU" "$gpuName, $vramGb GB VRAM (NVIDIA driver found)"
} else {
    $adapters = (Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }) -join "; "
    Show "WARN" "GPU" "No NVIDIA GPU found ($adapters). The model will run on the CPU: answers will be several times slower."
}

$total = $ramGb + $vramGb
if ($ramGb -lt 16) {
    Show "MISSING" "RAM" "$ramGb GB. gpt-oss:20b needs about 13 GB of RAM + VRAM plus room for Windows, PostgreSQL and the app: 16 GB is the minimum, 32 GB recommended."
} elseif ($total -lt 24) {
    Show "WARN" "RAM" "$ramGb GB RAM + $vramGb GB VRAM. Enough to run, but tight; 32 GB RAM recommended."
} else {
    Show "OK" "RAM" "$ramGb GB RAM + $vramGb GB VRAM"
}

$drive = (Split-Path -Qualifier $Root).TrimEnd(":")
$freeGb = [math]::Round((Get-PSDrive $drive).Free / 1GB)
if ($freeGb -lt 30) {
    Show "WARN" "Disk $($drive):" "$freeGb GB free. Plan about 30 GB: model 14 GB, packages 1 GB, plus your files. (Ollama stores models under your user profile unless OLLAMA_MODELS says otherwise.)"
} else {
    Show "OK" "Disk $($drive):" "$freeGb GB free"
}

# ---------------------------------------------------------------- software
Write-Host ""
Write-Host "Software" -ForegroundColor Cyan

$py = Get-Version "py" @("-3.12", "--version")
if (-not $py) { $py = Get-Version "python" @("--version") }
if ($py -match "Python 3\.12") { Show "OK" "Python" $py }
elseif ($py) { Show "WARN" "Python" "$py found, but the app is tested with Python 3.12. Install 3.12 from python.org." }
else { Show "MISSING" "Python" "Install Python 3.12 from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH')." }

$node = Get-Version "node" @("--version")
if ($node -match "^v(\d+)\.(\d+)") {
    $major = [int]$Matches[1]; $minor = [int]$Matches[2]
    if ($major -gt 22 -or ($major -eq 22 -and $minor -ge 12) -or ($major -eq 20 -and $minor -ge 19)) { Show "OK" "Node.js" $node }
    else { Show "WARN" "Node.js" "$node is too old to build the app (needs 20.19+ or 22.12+). Install the LTS from https://nodejs.org." }
} else {
    Show "MISSING" "Node.js" "Install the LTS from https://nodejs.org (needed to build the web app)."
}

$pgServices = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue)
if ($pgServices.Count -eq 0) {
    Show "MISSING" "PostgreSQL" "No PostgreSQL service. Install it from https://www.postgresql.org/download/windows/ and note the password and port."
} else {
    foreach ($s in $pgServices) {
        $state = if ($s.Status -eq "Running") { "OK" } else { "WARN" }
        Show $state "PostgreSQL" "$($s.Name): $($s.Status)"
    }
    $envFile = Join-Path $Root "backend\.env"
    $port = 5432
    if (Test-Path $envFile) {
        $m = Select-String -Path $envFile -Pattern '^\s*DB_PORT\s*=\s*(\d+)' | Select-Object -First 1
        if ($m) { $port = [int]$m.Matches[0].Groups[1].Value }
    }
    $listening = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listening) { Show "OK" "PostgreSQL" "listening on port $port" }
    else { Show "WARN" "PostgreSQL" "nothing listening on port $port. Set DB_PORT in backend\.env to the port you chose when installing." }
}

$ollamaExe = Get-Command ollama.exe -ErrorAction SilentlyContinue
if (-not $ollamaExe) {
    $default = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $default) { $ollamaExe = $default }
}
$tags = $null
try { $tags = Invoke-RestMethod "http://127.0.0.1:11434/api/tags" -TimeoutSec 3 } catch {}
if ($tags) {
    $names = @($tags.models | ForEach-Object { $_.name })
    Show "OK" "Ollama" "running; models: $(if ($names.Count) { $names -join ', ' } else { 'none yet' })"
    if ($names -contains "gpt-oss:20b") { Show "OK" "Model" "gpt-oss:20b is pulled" }
    else { Show "MISSING" "Model" "Run: ollama pull gpt-oss:20b   (about 14 GB)" }
} elseif ($ollamaExe) {
    Show "WARN" "Ollama" "installed but not running. Start Ollama from the Start menu."
} else {
    Show "MISSING" "Ollama" "Install it from https://ollama.com/download/windows"
}

# ---------------------------------------------------------------- project
Write-Host ""
Write-Host "This project" -ForegroundColor Cyan
if (Test-Path (Join-Path $Root "backend\.venv\Scripts\python.exe")) { Show "OK" "Backend venv" "backend\.venv" }
else { Show "INFO" "Backend venv" "not created yet (README, step 3)" }
if (Test-Path (Join-Path $Root "backend\.env")) { Show "OK" "Settings" "backend\.env" }
else { Show "INFO" "Settings" "backend\.env not created yet (README, step 3)" }

Write-Host ""
if ($script:problems -eq 0) { Write-Host "No blocking problems found." -ForegroundColor Green }
else { Write-Host "$($script:problems) thing(s) to install or fix (marked MISSING above)." -ForegroundColor Red }
Write-Host ""
