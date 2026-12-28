# Install the scan service on the Windows PC. Safe to re-run.
# Does NOT change the firewall, create services or startup tasks, or touch the GPU.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$py = (Get-Command py -ErrorAction SilentlyContinue)
if (-not $py) { throw "Python launcher 'py' not found. Install 64-bit Python 3.10+ from python.org first." }
# No quotes inside the Python code: PowerShell mangles nested quotes for native programs.
$ver = & py -3 -c 'import sys,struct;print(sys.version_info[0],sys.version_info[1],struct.calcsize(chr(80))*8)'
Write-Host "Python (major minor bits): $ver"
if (-not ($ver -match '^3 1[0-9] ')) { throw "Python 3.10 or newer required (found $ver)" }
if (-not ($ver -match ' 64$')) { Write-Warning "32-bit Python: use 64-bit Python with the 64-bit PaperStream IP (TWAIN x64) driver" }

if (-not (Test-Path .venv)) { & py -3 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip | Out-Null
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

$cfg = Join-Path $here "scanner.env"
if (-not (Test-Path $cfg)) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
    @(
        "SCANNER_TOKEN=$token",
        "SCAN_OUTPUT_DIR=$env:USERPROFILE\PokemonScans",
        "SCANNER_BIND=0.0.0.0",
        "SCANNER_PORT=8080",
        "SCANNER_SHEET_SOURCE=auto"
    ) | Set-Content -Encoding ASCII $cfg
    Write-Host "Created scanner.env with a new token. Put the same SCANNER_TOKEN in Sol's .env."
} else {
    Write-Host "scanner.env exists; left unchanged."
}
Write-Host "Done. Next: .\diagnose.ps1   then   .\start.ps1"
