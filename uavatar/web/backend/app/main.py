"""UAvatar web backend. Private services (Nancy bridge, Ollama, PostgreSQL) are never exposed directly."""
import secrets

from fastapi import FastAPI, Request

from app.core.errors import problem

import asyncio
import os
from urllib.parse import urlsplit

from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager

from app.api.v1 import auth, conversations, health, live_proxy, oidc, sessions, users
from app.services.workers import pool
from app.core import errors
from app.core.config import get_settings


def create_app() -> FastAPI:
    s = get_settings()
    if len(s.secret_key) < 32:
        raise RuntimeError("UAVATAR_SECRET_KEY must be set (at least 32 characters) - refusing to start")
    if s.secure_cookies:
        origin = urlsplit(s.public_base_url)
        if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.path or origin.query or origin.fragment or s.public_base_url not in s.allowed_origins):
            raise RuntimeError("Production requires a public HTTPS origin in UAVATAR_PUBLIC_BASE_URL and UAVATAR_ALLOWED_ORIGINS")
        if not s.database_url:
            raise RuntimeError("Production requires UAVATAR_DATABASE_URL")
        if not s.smtp_configured or s.smtp_port == 25:
            raise RuntimeError("Production requires authenticated STARTTLS SMTP settings on a submission port")

    @asynccontextmanager
    async def lifespan(_app):
        if s.runtime_mode == "accounts":
            yield
            return
        tasks = [asyncio.create_task(sessions.reaper())]
        if s.warm_workers:
            tasks.append(asyncio.create_task(pool.keep_warm()))
        yield
        for t in tasks:
            t.cancel()
        pool.shutdown()

    app = FastAPI(lifespan=lifespan, title="UAvatar API", version="0.1.0", openapi_url="/api/v1/openapi.json",
                  docs_url="/api/v1/docs" if s.env != "production" else None, redoc_url=None)
    errors.install(app)

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        request.state.request_id = "req_" + secrets.token_hex(8)
        # Cross-site request protection for every state-changing call (incl. login/register, which have no CSRF
        # token yet): a browser always sends Origin on cross-site POSTs; it must be one of our origins.
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin not in s.allowed_origins:
            response = problem(request, 403, "CSRF_INVALID", "Request origin not allowed")
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    live = (live_proxy.router, live_proxy.proxy_router) if s.runtime_mode == "accounts" else (live_proxy.router, sessions.router, conversations.router)
    for r in (health.router, auth.router, oidc.router, users.router) + live:
        app.include_router(r, prefix="/api/v1")
    www = os.path.join(s.ps_infra_dir, "SignallingWebServer", "www")
    if s.runtime_mode == "local" and os.path.isdir(www):
        app.mount("/api/v1/player", StaticFiles(directory=www), name="player")
    return app


app = create_app()
