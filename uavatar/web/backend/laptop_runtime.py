"""Serve the built UAvatar frontend and Nancy API on a single local origin."""

from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.main import app

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
INDEX = DIST / "index.html"
if not INDEX.is_file():
    raise RuntimeError("Build web/frontend before starting the laptop runtime.")

app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="frontend-assets")


@app.get("/{page:path}", include_in_schema=False)
def frontend(page: str, request: Request):
    if page == "api" or page.startswith("api/"):
        raise HTTPException(status_code=404)
    file = (DIST / page).resolve()
    if file.is_relative_to(DIST) and file.is_file():
        return FileResponse(file)
    if page and "text/html" not in request.headers.get("accept", ""):
        raise HTTPException(status_code=404)
    return FileResponse(INDEX, headers={"Cache-Control": "no-cache"})
