# Load scanner.env into the current process environment.
$cfg = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scanner.env"
if (-not (Test-Path $cfg)) { throw "scanner.env missing: run .\install.ps1 first" }
Get-Content $cfg | Where-Object { $_ -match '^\s*[A-Z_]+=' } | ForEach-Object {
    $k, $v = $_ -split '=', 2
    Set-Item -Path "env:$($k.Trim())" -Value $v.Trim()
}
