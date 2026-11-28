# UAvatar V1 — Test Matrix

Status column: Not run / Pass (commit, command) / Fail. Filled as phases land.

| Area | Test | Location (planned) | Status |
|---|---|---|---|
| Desktop | 23 in-process bridge test files | tools/bridge/test_*.py | Pass 23/23 at 9978406 (UAV-001) |
| Desktop | Live bridge tests (bridge, conversation, models, voice_e2e) | tools/bridge | Not run |
| Desktop | Unreal PIE + packaged 30 fps | tools/package.ps1, pie scripts | Not run |
| Backend | Migrations up/down on PostgreSQL | alembic | Pass (UAV-004, uavatar_test up/down/up) |
| Auth | register/verify/login/logout/reset; enumeration-safe; CSRF/Origin; rate limit; prefs isolation; OIDC state/PKCE | web/backend/tests/test_auth.py | Pass 11/11 (UAV-004, real PostgreSQL) |
| Auth | CSRF, session fixation, revocation, expiry, rate limits | tests/security | Not run |
| Auth | OIDC state/nonce/PKCE (mock provider); no email-match linking | tests/security | Not run |
| Isolation | User A cannot read/save/resume/delete/interrupt/stream B (guessed UUIDs, WS reconnect) | tests/security | Not run |
| Contract | OpenAPI 3.1 + AsyncAPI validate; problem+json errors | web/backend/tests/test_skeleton.py | Partial: OpenAPI 3.1, problem+json, request id, ready w/ real DB pass 5/5 (UAV-003); AsyncAPI not run |
| Sessions | Isolation (B cannot get/end/interrupt/stream A), capacity, video fallback, idempotency, CSRF, WS Origin/owner | web/backend/tests/test_sessions.py | Pass 3/3 (UAV-005) |
| Sessions | Real worker e2e: WAV mic -> transcript -> Nancy voice | web/backend/tests/e2e_voice.py | Pass (UAV-005, manual) |
| Sessions | Two concurrent real voice sessions | web/backend/tests/e2e_two_users.py | Pass (UAV-006): isolated, 2.0/2.2 s to first audio |
| Sessions | Interrupt, reconnect (no double capture/playback), idle expiry, worker release | tests/integration | Not run |
| Safety | Emergency phrase first via web session; dose rules unchanged | tests/integration | Not run |
| Capacity | Video full → 503 + voice offer; AI full → capacity error | tests/integration | Not run |
| History | Explicit save, repeat save (version), idempotency, rename If-Match, delete + no resurrection, bounded resume | web/backend/tests/test_conversations.py + e2e_voice --save-resume | Pass (UAV-007) |
| Frontend | Shell/nav/login/builder component tests | web/frontend/src/App.test.tsx | Pass 6/6 (UAV-003, `npx vitest run`) |
| Frontend | axe a11y | web/frontend | Not run |
| E2E | Browser: voice, save, open, resume, delete, video (fake mic = WAV, real workers) | web/frontend/e2e/full_e2e.js | Pass 12/12 x2 (2026-11-25) |
| Visual | Reference-viewport captures vs originals (masked) | UI_VISUAL_QA.md | Not run |
| Media | Real mic + playback + Nancy render (manual, recorded) | — | Not run |
