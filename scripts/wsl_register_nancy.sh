#!/usr/bin/env bash
# Give the OpenTalking custom avatar created from New-Nancy.jpg the stable id "nurse-nancy".
# Usage: bash wsl_register_nancy.sh <custom-avatar-dir-name>
set -euo pipefail
cd "$HOME/opentalking-workspace/opentalking/examples/avatars"
SRC="${1:?custom avatar dir}"
[ -d "$SRC" ] || { echo "missing $SRC"; exit 1; }
rm -rf nurse-nancy
cp -r "$SRC" nurse-nancy
../../.venv/bin/python - <<'EOF'
import json
p = "nurse-nancy/manifest.json"
m = json.load(open(p, encoding="utf-8"))
m["id"] = "nurse-nancy"
m["name"] = "Nurse Nancy"
json.dump(m, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(m["id"], m["model_type"], m["width"], m["height"], sorted(m.get("metadata", {}).keys()))
EOF
rm -rf "$SRC"
ls nurse-nancy
ss -ltn | grep -E ':(8210|5280) ' || true
