"""UAV-011: on Vercel (runtime_mode=accounts) forward live-session and saved-conversation calls to the Nancy runtime on
the GPU PC (UAVATAR_LIVE_RUNTIME_URL). Both use the same database, so the PC checks the same session cookie, CSRF
token and ownership itself. Voice audio does not pass here: the browser opens its WebSocket to the PC directly with
a single-use ticket (UAVATAR_LIVE_WS_BASE). If the PC is off, callers get 503 LIVE_RUNTIME_UNAVAILABLE."""
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.core.config import get_settings
from app.core.errors import ApiError

router = APIRouter(tags=["live"])            # /live/config (both modes)
proxy_router = APIRouter(tags=["live"])      # forwarding (accounts mode only)
FORWARD = ("cookie", "origin", "content-type", "x-csrf-token", "idempotency-key", "if-match", "accept")


@router.get("/live/config")
def live_config():
    s = get_settings()
    return {"ws_base": s.live_ws_base, "video_enabled": s.video_enabled, "daily_minutes": s.daily_live_minutes}


async def forward(request: Request, path: str) -> Response:
    base = get_settings().live_runtime_url.rstrip("/")
    if not base:
        raise ApiError(503, "LIVE_RUNTIME_UNAVAILABLE", "Live Nancy sessions are unavailable on this deployment.", fallback_available=False)
    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD}
    try:
        async with httpx.AsyncClient(timeout=25) as c:
            r = await c.request(request.method, f"{base}/api/v1/{path}", params=request.query_params,
                                content=await request.body(), headers=headers)
    except httpx.HTTPError:
        raise ApiError(503, "LIVE_RUNTIME_UNAVAILABLE", "Nancy is offline right now. Please try again later.", fallback_available=False)
    keep = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "retry-after", "x-request-id")}
    return Response(r.content, status_code=r.status_code, headers=keep)


for prefix in ("sessions", "conversations"):
    def _make(prefix=prefix):
        async def proxy(request: Request, rest: str = ""):
            return await forward(request, prefix + (f"/{rest}" if rest else ""))
        return proxy
    proxy_router.add_api_route(f"/{prefix}", _make(), methods=["GET", "POST"], include_in_schema=False)
    proxy_router.add_api_route(f"/{prefix}/{{rest:path}}", _make(), methods=["GET", "POST", "PATCH", "DELETE"], include_in_schema=False)
