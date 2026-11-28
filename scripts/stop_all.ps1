# Stops OpenTalking + Nancy gateway started by the scripts in this folder (only those PIDs and their children).
$root = Split-Path $PSScriptRoot -Parent
$pids = @()
foreach ($f in 'logs\opentalking.pids','logs\gateway.pid') { $p = Join-Path $root $f; if (Test-Path $p) { $pids += Get-Content $p; Remove-Item $p } }
foreach ($id in $pids) { if ($id) { taskkill /PID $id /T /F 2>$null | Out-Null; "stopped $id" } }
