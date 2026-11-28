# UAvatar V1 — Local Setup (Windows 11)

Draft (UAV-001). Completed as each phase lands; commands here are only those actually verified.

Prerequisites found on the dev PC: Node 26.13, Python 3.12.10, UE 5.8, RTX 3050 8 GB. PostgreSQL 17.12 installed (UAV-002, winget `PostgreSQL.PostgreSQL.17`, service `postgresql-x64-17`, automatic).

## Run the website (verified 2026-11-24, UAV-003)
- Frontend: `cd web/frontend && npm install && npm run dev` -> http://127.0.0.1:5173 (proxies /api to :8000). Tests: `npx vitest run`; build: `npm run build`.
- Backend: `cd web/backend && python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt`;
  load env (`set -a; . C:/NancyData/uavatar/db.env; set +a` in Git Bash) then `.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
  Tests: `.venv/Scripts/python -m pytest -q`.

## Auth setup (UAV-004)
- `C:/NancyData/uavatar/db.env` also holds `UAVATAR_SECRET_KEY`. Migrate: `.venv/Scripts/python -m alembic upgrade head` (env loaded).
- AI providers (UAV-036, optional): copy `web/backend/.env.example` to `web/backend/.env` (git-ignored), fill keys, and load it with db.env before starting the backend (`. ./.env`). Empty keys = local models only.
- Dev mail: verification/reset emails are `.eml` files in `C:/NancyData/uavatar/outbox/` (open the newest, click the link).
- Google/Microsoft: add `UAVATAR_GOOGLE_CLIENT_ID/SECRET`, `UAVATAR_MICROSOFT_CLIENT_ID/SECRET` (+ optional `UAVATAR_MICROSOFT_TENANT`)
  to db.env and register redirect URIs `http://127.0.0.1:5173/api/v1/auth/google/callback` and `.../microsoft/callback`.

## Private laptop testing

Build the frontend with `npm run build` from `web/frontend`. On the Windows GPU host, load the existing local backend environment from outside the repository. Set `UAVATAR_RUNTIME_MODE=local`, `UAVATAR_MAX_VOICE_SESSIONS=1`, `UAVATAR_MAX_VIDEO_SESSIONS=1`, and `UAVATAR_WARM_WORKERS=0` for a single-user test.

Set `UAVATAR_PUBLIC_BASE_URL` to the desktop's private Tailscale HTTPS URL, without a trailing slash. Set `UAVATAR_ALLOWED_ORIGINS` to a JSON array containing that origin.

From `web/backend`, start the API and compiled frontend together.

```powershell
.venv/Scripts/python.exe -m uvicorn laptop_runtime:app --host 127.0.0.1 --port 8001
```

On the desktop, run `tailscale serve --bg http://127.0.0.1:8001`. Use `tailscale serve status` to find the HTTPS URL. The laptop must be on the same tailnet and have access to the desktop. Test Voice AI and live video separately. Keep the internal bridge, signalling server, PostgreSQL, and Ollama on loopback. If another local Nancy API is running, avoid starting Unreal sessions on both processes at the same time.

## Public live access (UAV-011) - owner steps
1. PC env file (outside git): `UAVATAR_DATABASE_URL` = the Neon runtime role URL (same database as Vercel),
   `UAVATAR_PUBLIC_BASE_URL=https://uavatar-ai-nancy.vercel.app`, `UAVATAR_ALLOWED_ORIGINS=["https://uavatar-ai-nancy.vercel.app"]`,
   `UAVATAR_DAILY_LIVE_MINUTES=15`, `UAVATAR_VIDEO_ENABLED=false`, `UAVATAR_MAX_VIDEO_SESSIONS=1`.
2. Run the PC runtime (`laptop_runtime:app` on 127.0.0.1:8001) and publish it: `tailscale funnel --bg 8001`.
3. Vercel env: `UAVATAR_LIVE_RUNTIME_URL=https://<pc-funnel-host>`, `UAVATAR_LIVE_WS_BASE=wss://<pc-funnel-host>`; redeploy.
4. Test from a phone on mobile data: sign in on the Vercel site, Voice AI, talk.

## PostgreSQL (verified 2026-11-24)
- `listen_addresses = 'localhost'` (ALTER SYSTEM) - listens on 127.0.0.1 and ::1 only (checked with Get-NetTCPConnection).
- Databases `uavatar` and `uavatar_test`, owner role `uavatar_owner` (migrations); app role `uavatar_app`
  (CONNECT + table DML via default privileges; cannot create tables - verified "permission denied for schema public").
- Secrets live outside git in `C:/NancyData/uavatar/` (`pg_superuser.txt`, `db.env`), readable only by the
  Windows user. Never copy them into the repo, handoff or logs.

## Pixel Streaming (UAV-002, partial)
- `unreal/MyProject.uproject` enables `PixelStreaming2`; `unreal/Config/DefaultGame.ini` sets
  `InitializeDefaultStreamer=False`, `AutoStartStream=False`, so the desktop app creates no streamer
  (verified in a `-game` launch log). Video workers pass
  `-PixelStreamingInitializeDefaultStreamer=true -PixelStreamingAutoStartStream=true -PixelStreamingConnectionURL=ws://127.0.0.1:<port>`.
- Epic signalling server + browser player: `C:/NancyData/uavatar/ps-infra` (EpicGames/PixelStreamingInfrastructure,
  branch UE5.8 @ 818bc49, outside the repo). **Not built yet** - npm install/build awaits owner permission.

Secrets come from environment / `web/backend/.env` (git-ignored): `DATABASE_URL`, `SESSION_SECRET`,
`GOOGLE_CLIENT_ID/SECRET`, `MICROSOFT_CLIENT_ID/SECRET/TENANT`, `SMTP_*`, `PUBLIC_BASE_URL`.
OIDC redirect URLs to register: `<PUBLIC_BASE_URL>/api/v1/auth/{google,microsoft}/callback`.
Google/Microsoft sign-in needs internet even though Nancy runs locally.
