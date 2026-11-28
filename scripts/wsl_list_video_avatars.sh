#!/usr/bin/env bash
# List OpenTalking avatars that carry real motion (multiple frames or a source/template video).
cd "$HOME/opentalking-workspace/opentalking/examples/avatars" || exit 1
for d in */; do
  d=${d%/}
  frames=$(find "$d" -maxdepth 2 -name 'frame_*' | wc -l)
  vids=$(find "$d" -maxdepth 3 \( -name '*.mp4' -o -name '*.webm' \) | wc -l)
  [ "$frames" -gt 1 ] || [ "$vids" -gt 0 ] || continue
  mt=$(python3 -c "import json;m=json.load(open('$d/manifest.json'));print(m.get('model_type'),m.get('width'),m.get('height'),m.get('name'))" 2>/dev/null)
  echo "$d | frames=$frames videos=$vids | $mt"
done
