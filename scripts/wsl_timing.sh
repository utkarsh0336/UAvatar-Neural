#!/usr/bin/env bash
# Print the last N OpenTalking speak timings (key fields) + current VRAM, and the slice/prebuffer env of the server.
N=${1:-2}
grep 'Speak pipeline timing' "$HOME/opentalking-workspace/logs/opentalking-api-8210.log" | tail -"$N" |
  grep -oE '(llm_first_token_ms|first_chunk_queued_ms|first_flashtalk_return_ms|flashtalk_generate_sum_ms|flashtalk_chunks)=[0-9]+' | paste -sd' '
PID=$(pgrep -f opentalking-unified | head -1)
[ -n "$PID" ] && tr '\0' '\n' < "/proc/$PID/environ" | grep -aE 'QUICKTALK_SLICE_LEN|FLASHTALK_PREBUFFER' | paste -sd' '
nvidia-smi --query-gpu=memory.used --format=csv,noheader
