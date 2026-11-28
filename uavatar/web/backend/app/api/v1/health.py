from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db.session import database_ok

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live():
    return {"status": "ok"}


@router.get("/ready")
def ready():
    db = database_ok()
    return JSONResponse({"status": "ok" if db else "degraded", "database": db}, status_code=200 if db else 503)
