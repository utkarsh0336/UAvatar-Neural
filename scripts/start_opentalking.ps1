# Starts OpenTalking (unified API + WebUI dev server) wired to the Nancy gateway. Localhost only.
#   -Backend mock    : infrastructure validation on native Windows (static mock frames, NOT a neural avatar)
#   (QuickTalk runs in WSL2: scripts/wsl_start_quicktalk.sh)
param([string]$Backend = 'mock', [int]$ApiPort = 8210, [int]$WebPort = 5280, [string]$Voice = 'jade')
$ErrorActionPreference = 'Stop'
# License gate (docs_neural/Model_Licenses.md): QuickTalk weights (unstated) + InsightFace buffalo_l (non-commercial).
if ($env:NANCY_DEPLOYMENT -eq 'commercial' -and $Backend -ne 'mock') {
  throw "Backend '$Backend' is licensed for evaluation only; commercial deployment blocked (see docs_neural/Model_Licenses.md)."
}
$root = Split-Path $PSScriptRoot -Parent
$ot = Join-Path $root 'opentalking'
foreach ($l in Get-Content (Join-Path $root 'secrets\gateway.env')) { if ($l -match '^([A-Z_]+)=(.*)$') { Set-Item "env:$($Matches[1])" $Matches[2] } }
$gw = 'http://127.0.0.1:8790/v1'
$cfg = @{
  OPENTALKING_API_HOST = '127.0.0.1'; OPENTALKING_UNIFIED_HOST = '127.0.0.1'; OPENTALKING_API_PORT = "$ApiPort"; OPENTALKING_UNIFIED_PORT = "$ApiPort"
  OPENTALKING_WEB_HOST = '127.0.0.1'; OPENTALKING_WEB_PORT = "$WebPort"
  OPENTALKING_CORS_ORIGINS = "http://127.0.0.1:$WebPort,http://localhost:$WebPort"
  OPENTALKING_DEFAULT_MODEL = $Backend; OPENTALKING_DEFAULT_FPS = '25'
  OPENTALKING_LLM_PROVIDER = 'openai_compatible'; OPENTALKING_LLM_BASE_URL = $gw
  OPENTALKING_LLM_API_KEY = $env:NANCY_GATEWAY_KEY; OPENTALKING_LLM_MODEL = 'nancy'
  OPENTALKING_STT_DEFAULT_PROVIDER = 'openai_compatible'; OPENTALKING_STT_OPENAI_BASE_URL = $gw
  OPENTALKING_STT_OPENAI_API_KEY = $env:NANCY_GATEWAY_KEY; OPENTALKING_STT_OPENAI_MODEL = 'nancy-whisper'
  OPENTALKING_TTS_DEFAULT_PROVIDER = 'openai_compatible'; OPENTALKING_TTS_OPENAI_BASE_URL = $gw
  OPENTALKING_TTS_OPENAI_API_KEY = $env:NANCY_GATEWAY_KEY; OPENTALKING_TTS_OPENAI_MODEL = 'nancy-voice'
  OPENTALKING_TTS_OPENAI_VOICE = $Voice; OPENTALKING_TTS_OPENAI_RESPONSE_FORMAT = 'pcm'
  OPENTALKING_TTS_SAMPLE_RATE = '16000'; VITE_BACKEND_PORT = "$ApiPort"; PYTHONIOENCODING = 'utf-8'
}
foreach ($k in $cfg.Keys) { Set-Item "env:$k" $cfg[$k] }
Remove-Item env:NANCY_GATEWAY_KEY
$logs = Join-Path $root 'logs'; New-Item -ItemType Directory -Force $logs | Out-Null
$api = Start-Process (Join-Path $ot '.venv\Scripts\opentalking-unified.exe') -WorkingDirectory $ot -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput "$logs\opentalking-api.log" -RedirectStandardError "$logs\opentalking-api.err.log"
$web = Join-Path $ot 'apps\web'
if (-not (Test-Path "$web\node_modules")) { Push-Location $web; npm ci --no-audit --no-fund | Out-Null; Pop-Location }
$ui = Start-Process 'cmd.exe' -ArgumentList "/c npm run dev -- --host 127.0.0.1 --port $WebPort --strictPort" -WorkingDirectory $web `
  -WindowStyle Hidden -PassThru -RedirectStandardOutput "$logs\opentalking-web.log" -RedirectStandardError "$logs\opentalking-web.err.log"
"$($api.Id)`n$($ui.Id)" | Out-File -Encoding ascii "$logs\opentalking.pids"
"OpenTalking ($Backend): API http://127.0.0.1:$ApiPort  WebUI http://127.0.0.1:$WebPort"
