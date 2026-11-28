#!/usr/bin/env bash
# Stop OpenTalking (API + WebUI) inside WSL and confirm ports 8210/5280 are free.
cd "$HOME/opentalking-workspace/opentalking" && bash scripts/quickstart/stop_all.sh >/dev/null 2>&1 || true
for _ in $(seq 1 20); do
  ss -ltn | grep -qE ':(8210|5280) ' || { echo "stopped"; exit 0; }
  sleep 0.5
done
pkill -f opentalking-unified || true; pkill -f "vite" || true
sleep 1
ss -ltn | grep -E ':(8210|5280) ' && { echo "ports still busy"; exit 1; } || echo "stopped"
