#!/usr/bin/env bash
# UAvatar-Neural: resumable WSL2 setup (official windows-deployment.md, upstream 8c739a5a).
# Run inside Ubuntu-22.04:  bash /mnt/c/Users/USER/Desktop/UAvatar-Neural/scripts/wsl_setup.sh
# Re-running is safe: every step is skipped once it has completed.
set -euo pipefail
PIN=8c739a5a6f114daf71aeace832a668c3ad60f536
export DIGITAL_HUMAN_HOME="${DIGITAL_HUMAN_HOME:-$HOME/opentalking-workspace}"
export OPENTALKING_HOME="$DIGITAL_HUMAN_HOME/opentalking"
export OPENTALKING_QUICKTALK_ASSET_ROOT="$DIGITAL_HUMAN_HOME/models/quicktalk"
CK="$OPENTALKING_QUICKTALK_ASSET_ROOT/checkpoints"
log(){ echo "[setup] $*"; }

log "1/6 apt base deps"
if ! command -v ffmpeg >/dev/null || ! command -v git-lfs >/dev/null; then
  sudo apt update
  sudo apt install -y python3-pip python3-venv python3-dev build-essential pkg-config \
    curl wget git git-lfs rsync unzip ffmpeg jq iproute2 procps psmisc libgl1 libglib2.0-0
  git lfs install
fi

log "2/6 Node.js >= 18"
if ! node -e "process.exit(Number(process.versions.node.split('.')[0])<18)" 2>/dev/null; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
  sudo apt install -y nodejs
fi

log "3/6 uv"
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh

log "4/6 GPU visibility"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader

log "5/6 OpenTalking @ $PIN"
mkdir -p "$DIGITAL_HUMAN_HOME/logs" "$DIGITAL_HUMAN_HOME/run" "$CK"
[ -d "$OPENTALKING_HOME/.git" ] || git clone https://github.com/datascale-ai/opentalking.git "$OPENTALKING_HOME"
git -C "$OPENTALKING_HOME" checkout --quiet "$PIN"
cd "$OPENTALKING_HOME"
# Upstream has no uv.lock and `uv sync` fails resolving onnxruntime-gpu for py3.10 (verified on Windows 2026-11-28),
# so use the documented pip-compatible path inside an isolated 3.11 venv.
[ -x .venv/bin/python ] || uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e ".[dev,models,quicktalk-cuda]"
.venv/bin/python -c "import torch;print('torch',torch.__version__,'cuda',torch.cuda.is_available(),torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
[ -d apps/web/node_modules ] || (cd apps/web && npm ci)

log "6/6 QuickTalk weights -> $CK (outside Git)"
[ -f "$CK/quicktalk.pth" ] || uv tool run --from "huggingface_hub[cli]" hf download datascale-ai/quicktalk --local-dir "$CK"
for f in quicktalk.pth repair.npy; do test -f "$CK/$f" && log "ok $f"; done
test -d "$CK/chinese-hubert-large" && log "ok chinese-hubert-large"
log "DONE. Tell Claude: 'WSL setup finished' to continue with the Phase 2 baseline."
