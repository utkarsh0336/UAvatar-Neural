#!/usr/bin/env bash
# Official offline QuickTalk benchmark (opentalking-quicktalk-bench) + peak GPU memory sampling.
# Driving audio = Nancy's real TTS output (evidence/gateway/tts_jade.wav: contains P/B/M bilabials).
# Usage: bash wsl_quicktalk_bench.sh [template_video] [audio_wav]
set -euo pipefail
WIN=/mnt/c/Users/USER/Desktop/UAvatar-Neural
OT=$HOME/opentalking-workspace/opentalking
ASSETS=$HOME/opentalking-workspace/models/quicktalk
TPL=${1:-$OT/examples/avatars/companion/companion-scaled.mp4}
AUD=${2:-$WIN/evidence/gateway/tts_jade.wav}
OUT=$WIN/evidence/quicktalk; mkdir -p "$OUT"
NAME=$(basename "${TPL%.*}")_$(basename "${AUD%.*}")
cd "$OT"
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$OUT/$NAME.vram.txt" &
SMI=$!
T0=$(date +%s.%N)
set +e
.venv/bin/opentalking-quicktalk-bench --asset-root "$ASSETS" --template-video "$TPL" --audio "$AUD" \
  --output "$OUT/$NAME.mp4" --device cuda:0 2>&1 | tee "$OUT/$NAME.log"
RC=${PIPESTATUS[0]}
set -e
T1=$(date +%s.%N)
kill $SMI 2>/dev/null || true
BASE=$(head -1 "$OUT/$NAME.vram.txt"); PEAK=$(sort -n "$OUT/$NAME.vram.txt" | tail -1)
ADUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$AUD")
VINFO=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height,nb_frames,r_frame_rate -of csv=p=0 "$OUT/$NAME.mp4" 2>/dev/null || echo none)
printf '{"rc":%s,"wall_s":%.2f,"audio_s":%s,"vram_baseline_mib":%s,"vram_peak_mib":%s,"video":"%s"}\n' \
  "$RC" "$(echo "$T1 - $T0" | bc)" "$ADUR" "$BASE" "$PEAK" "$VINFO" | tee "$OUT/$NAME.summary.json"
exit $RC
