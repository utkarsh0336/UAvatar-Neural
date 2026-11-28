"""openapi.json must match the running app (no undocumented endpoint drift). Regenerate with:
    python -c "import json; from app.main import create_app; json.dump(create_app().openapi(), open('openapi.json','w'), indent=1)"
"""
import json
import os

from app.main import create_app


def test_openapi_file_matches_app():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "openapi.json"), encoding="utf-8") as f:
        saved = json.load(f)
    live = json.loads(json.dumps(create_app().openapi()))
    missing = sorted(set(live["paths"]) - set(saved["paths"]))
    assert not missing and saved == live, f"openapi.json is out of date; missing paths: {missing}"
