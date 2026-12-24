#Requires -Version 5.1
<#
.SYNOPSIS
    Starts the PythonVertex local bridge & Swarm Dashboard server on http://127.0.0.1:8090.
#>
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$ServerPy = Join-Path $Root "Scripts\SwarmDashboardServer.py"

if (-not (Test-Path $VenvPy)) {
    Write-Host "Virtual environment not found. Running .\install.ps1 first..." -ForegroundColor Yellow
    & (Join-Path $Root "install.ps1")
}

Write-Host "Starting PythonVertex Server at http://127.0.0.1:8090 (Ctrl+C to stop)..." -ForegroundColor Cyan
Set-Location -LiteralPath (Join-Path $Root "Scripts")
& $VenvPy $ServerPy