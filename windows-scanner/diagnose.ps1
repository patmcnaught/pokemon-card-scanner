# Run diagnostics (no paper is fed unless -FeedTest is given).
param([switch]$FeedTest, [string]$SolUrl = "")
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here "_env.ps1")
$a = @("diagnose.py")
if ($FeedTest) { $a += "--feed-test" }
if ($SolUrl) { $a += @("--sol", $SolUrl) }
& (Join-Path $here ".venv\Scripts\python.exe") @a
