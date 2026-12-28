# Stop the scan service started by start.ps1. Scanned batches are kept.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $here "scan_server.pid"
if (-not (Test-Path $pidFile)) { Write-Host "Not running (no pid file)"; exit 0 }
$id = Get-Content $pidFile
$proc = Get-Process -Id $id -ErrorAction SilentlyContinue
if ($proc) { Stop-Process -Id $id; Write-Host "Stopped pid $id" } else { Write-Host "Process $id not found" }
Remove-Item $pidFile -ErrorAction SilentlyContinue
