# Start the UAvatar website (worktree branch neural-video) with the NEURAL video engine, localhost only.
#   API  http://127.0.0.1:8000   Web (Vite) http://127.0.0.1:5173
# Requires OpenTalking+QuickTalk running in WSL (scripts/wsl_start_quicktalk.sh) on 127.0.0.1:8210.
# -Engine metahuman starts the same site with the original Unreal/Pixel Streaming video (default behaviour).
param([string]$Engine = 'neural', [string]$Avatar = 'nurse-nancy', [string]$Repo = (Join-Path (Split-Path $PSScriptRoot -Parent) 'uavatar'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$logs = Join-Path $root 'logs'; New-Item -ItemType Directory -Force $logs | Out-Null
foreach ($f in 'C:\NancyData\uavatar\db.env', 'C:\NancyData\uavatar\ai.env') {   # values never printed
  foreach ($l in Get-Content $f) { if ($l -match '^\s*([A-Z_]+)\s*=\s*(.*)$') { Set-Item "env:$($Matches[1])" $Matches[2].Trim('"') } }
}
$env:UAVATAR_VIDEO_ENGINE = $Engine
$env:UAVATAR_NEURAL_AVATAR_ID = $Avatar   # OpenTalking avatar id (nurse-nancy = photo; built-in video avatars move naturally)
$env:PYTHONIOENCODING = 'utf-8'
if ($Engine -eq 'neural') {
  try { Invoke-RestMethod http://127.0.0.1:8210/health -TimeoutSec 3 | Out-Null } catch { throw 'OpenTalking is not running on 127.0.0.1:8210 (start scripts/wsl_start_quicktalk.sh first)' }
}
$py = Join-Path $Repo 'web\backend\.venv\Scripts\python.exe'
$api = Start-Process $py -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000' `
  -WorkingDirectory "$Repo\web\backend" -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput "$logs\website-api.log" -RedirectStandardError "$logs\website-api.err.log"
$web = Start-Process 'cmd.exe' -ArgumentList '/c','npm run dev -- --host 127.0.0.1 --port 5173 --strictPort' `
  -WorkingDirectory "$Repo\web\frontend" -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput "$logs\website-web.log" -RedirectStandardError "$logs\website-web.err.log"
"$($api.Id)`n$($web.Id)" | Out-File -Encoding ascii "$logs\website.pids"
"Website ($Engine video engine): http://127.0.0.1:5173  (API pid $($api.Id), web pid $($web.Id))"
