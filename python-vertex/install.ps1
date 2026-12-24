#Requires -Version 5.1
<#
.SYNOPSIS
    Sets up a local Python virtual environment and bridge configuration for PythonVertex.
#>
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

Write-Host "=== PythonVertex Installer ===" -ForegroundColor Cyan

# 1. Locate Python 3.10+
$PyExe = $null
foreach ($cand in @("python", "py")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if ($cmd) {
        $ver = & $cmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver) {
            $PyExe = $cmd.Source
            Write-Host "Found Python $ver at: $PyExe" -ForegroundColor Green
            break
        }
    }
}
if (-not $PyExe) {
    throw "Python 3.10+ was not found on PATH. Install Python from https://www.python.org/downloads/ and re-run."
}

# 2. Create virtual environment
$VenvDir = Join-Path $Root ".venv"
$VenvPy  = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "Creating virtual environment (.venv)..." -ForegroundColor Cyan
    & $PyExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment." }
}

# 3. Install dependencies
Write-Host "Installing Python dependencies..." -ForegroundColor Cyan
& $VenvPy -m pip install --upgrade pip
& $VenvPy -m pip install -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

# 4. Ensure runtime Config directories exist
$CfgDir = Join-Path $Root "Config"
foreach ($sub in @("SwarmSessions", "AiStudioCache", "SessionKnowledge", "VectorIndex", "Attachments", "Exports", "Logs")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $CfgDir $sub) | Out-Null
}

# 5. Generate local_bridge_config.json with random 64-hex token if missing
$BridgeCfgPath = Join-Path $CfgDir "local_bridge_config.json"
if (-not (Test-Path $BridgeCfgPath)) {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    $token = ($bytes | ForEach-Object { $_.ToString("x2") }) -join ""
    $cfg = [ordered]@{
        token              = $token
        trusted_folders    = @((Split-Path -Parent $Root))
        default_permission = "review"
        drive_root         = "G:\My Drive"
    } | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText($BridgeCfgPath, ($cfg.Replace("`r`n","`n").Replace("`n","`r`n")), (New-Object System.Text.UTF8Encoding($false)))
    Write-Host ""
    Write-Host "Generated new Local Bridge config: $BridgeCfgPath" -ForegroundColor Green
    Write-Host "Your Local Bridge Bearer Token (paste into AI Studio -> Run settings -> Local tools -> Settings):" -ForegroundColor Yellow
    Write-Host "  $token" -ForegroundColor White
    Write-Host ""
} else {
    Write-Host "Existing Config\local_bridge_config.json preserved." -ForegroundColor DarkGray
}

Write-Host "=== Installation complete! Run .\start.ps1 to start the server on http://127.0.0.1:8090 ===" -ForegroundColor Green