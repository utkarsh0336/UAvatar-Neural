# Starts the Nancy gateway (localhost only). Creates a random local key once in secrets\gateway.env (never commit).
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$sec = Join-Path $root 'secrets'; New-Item -ItemType Directory -Force $sec | Out-Null
$envf = Join-Path $sec 'gateway.env'
if (-not (Test-Path $envf)) {
  $b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  "NANCY_GATEWAY_KEY=$([Convert]::ToBase64String($b).TrimEnd('=').Replace('+','-').Replace('/','_'))" | Out-File -Encoding ascii $envf
}
foreach ($l in Get-Content $envf) { if ($l -match '^([A-Z_]+)=(.*)$') { Set-Item "env:$($Matches[1])" $Matches[2] } }
New-Item -ItemType Directory -Force (Join-Path $root 'logs') | Out-Null
$py = (Get-Command python).Source   # system Python = same interpreter the AI-Avatar bridge uses
$p = Start-Process $py -ArgumentList "`"$root\nancy_gateway\gateway.py`"" -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput "$root\logs\gateway.log" -RedirectStandardError "$root\logs\gateway.err.log"
$p.Id | Out-File -Encoding ascii (Join-Path $root 'logs\gateway.pid')
"gateway pid $($p.Id) -> http://127.0.0.1:8790/v1 (logs\gateway.log)"
