# Start the scan service in its own window. -Simulate runs without the scanner.
param([switch]$Simulate, [switch]$Foreground)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here "_env.ps1")
$pidFile = Join-Path $here "scan_server.pid"
if (Test-Path $pidFile) {
    $old = Get-Content $pidFile
    if (Get-Process -Id $old -ErrorAction SilentlyContinue) { Write-Host "Already running (pid $old)"; exit 0 }
}
$pyArgs = @("scan_server.py")
if ($Simulate) { $pyArgs += "--simulate" }
$python = Join-Path $here ".venv\Scripts\python.exe"
if ($Foreground) { & $python @pyArgs; exit $LASTEXITCODE }
$p = Start-Process -FilePath $python -ArgumentList $pyArgs -WorkingDirectory $here -PassThru -WindowStyle Minimized
$p.Id | Set-Content $pidFile
Write-Host "Started scan service (pid $($p.Id)) on port $env:SCANNER_PORT. Log: $env:SCAN_OUTPUT_DIR\logs\scan_server.log"
