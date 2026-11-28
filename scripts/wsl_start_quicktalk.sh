#!/usr/bin/env bash
# Start OpenTalking + QuickTalk (local CUDA backend) inside WSL2, wired to the Nancy gateway on Windows (127.0.0.1:8790,
# reachable through mirrored networking). Localhost only. Evaluation licence only (docs_neural/Model_Licenses.md).
#   wsl -d Ubuntu-22.04 -- bash /mnt/c/Users/USER/Desktop/UAvatar-Neural/scripts/wsl_start_quicktalk.sh
set -euo pipefail
if [ "${NANCY_DEPLOYMENT:-}" = "commercial" ]; then
  echo "QuickTalk/InsightFace are evaluation-only; commercial deployment blocked." >&2; exit 2
fi
WIN=/mnt/c/Users/USER/Desktop/UAvatar-Neural
export DIGITAL_HUMAN_HOME="${DIGITAL_HUMAN_HOME:-$HOME/opentalking-workspace}"
export OPENTALKING_HOME="$DIGITAL_HUMAN_HOME/opentalking"
export OPENTALKING_MODEL_ROOT="$DIGITAL_HUMAN_HOME/models"
export OPENTALKING_QUICKTALK_ASSET_ROOT="$OPENTALKING_MODEL_ROOT/quicktalk"
export OPENTALKING_QUICKTALK_BACKEND=local
export OPENTALKING_QUICKTALK_WORKER_CACHE=1
export OPENTALKING_TORCH_DEVICE=cuda:0
export OPENTALKING_QUICKTALK_DEVICE=cuda:0
export PATH="$HOME/.local/bin:$PATH"
# Measured on RTX 3050 (docs_neural/Performance_Benchmark.md): first QuickTalk chunk 4.2 s -> 0.67 s, RTF 0.9 -> 0.79
export OPENTALKING_QUICKTALK_SLICE_LEN="${OPENTALKING_QUICKTALK_SLICE_LEN:-12}"
export FLASHTALK_PREBUFFER_CHUNKS="${FLASHTALK_PREBUFFER_CHUNKS:-1}"

KEY=$(grep '^NANCY_GATEWAY_KEY=' "$WIN/secrets/gateway.env" | cut -d= -f2- | tr -d '\r')
GW=http://127.0.0.1:8790/v1
curl -fsS -m 3 http://127.0.0.1:8790/health >/dev/null || { echo "Nancy gateway not reachable on 127.0.0.1:8790 (start scripts/start_gateway.ps1; check .wslconfig mirrored)" >&2; exit 3; }

export OPENTALKING_API_HOST=127.0.0.1 OPENTALKING_UNIFIED_HOST=127.0.0.1 OPENTALKING_WEB_HOST=127.0.0.1
export OPENTALKING_CORS_ORIGINS="http://127.0.0.1:5280,http://localhost:5280"
export OPENTALKING_DEFAULT_MODEL=quicktalk OPENTALKING_DEFAULT_FPS=25
export OPENTALKING_LLM_PROVIDER=openai_compatible OPENTALKING_LLM_BASE_URL=$GW OPENTALKING_LLM_API_KEY=$KEY OPENTALKING_LLM_MODEL=nancy
export OPENTALKING_STT_DEFAULT_PROVIDER=openai_compatible OPENTALKING_STT_OPENAI_BASE_URL=$GW OPENTALKING_STT_OPENAI_API_KEY=$KEY OPENTALKING_STT_OPENAI_MODEL=nancy-whisper
export OPENTALKING_TTS_DEFAULT_PROVIDER=openai_compatible OPENTALKING_TTS_OPENAI_BASE_URL=$GW OPENTALKING_TTS_OPENAI_API_KEY=$KEY
export OPENTALKING_TTS_OPENAI_MODEL=nancy-voice OPENTALKING_TTS_OPENAI_VOICE="${NANCY_VOICE:-jade}" OPENTALKING_TTS_OPENAI_RESPONSE_FORMAT=pcm
export OPENTALKING_TTS_SAMPLE_RATE=16000
unset KEY

cd "$OPENTALKING_HOME"
exec bash scripts/start_unified.sh --backend local --model quicktalk --api-port 8210 --web-port 5280 --host 127.0.0.1
