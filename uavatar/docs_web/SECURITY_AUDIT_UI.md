# UAvatar V1 — Security Audit

## Findings from the UAV-001 audit
| # | Risk | Mitigation (planned) | Status |
|---|---|---|---|
| S1 | Bridge globals would mix users' history/cancel/language | One bridge worker process per session (D-ARCH) | Open |
| S2 | Bridge host actions (open_app/open_link/timers) and host webcam reachable from a web turn | `--web-worker` disables actions, presence, local mic | Open |
| S3 | Bridge/Ollama/DB must stay private | Bind 127.0.0.1; per-worker token; only FastAPI reaches PostgreSQL | PostgreSQL done (localhost only, least-privilege app role); bridge/worker open |
| S4 | Transcripts/medical details in logs | Bridge web workers log without user text; backend logs IDs only | Open |
| S5 | Account takeover via email-match linking | No linking in V1 (D-LINK); OIDC identity keyed by (provider, subject) | Open |
| S7 | Epic signalling server listens on all interfaces (no bind option) | `wilbur_local.cjs` forces 127.0.0.1 (verified netstat); browser reaches it only via the authenticated proxy | Done (UAV-008) |
| S8 | Microsoft `email` claim is not always verified (squatting) | Review fix: Microsoft email accepted only with `xms_edov`; `preferred_username` never used; else email_unavailable | Done (UAV-010, tested) |
| S10 | Reset token for an account without a password crashed (500) | Review fix: returns TOKEN_INVALID | Done (UAV-010, tested) |
| S11 | Empty secret key signs CSRF tokens with no secret | Review fix: backend refuses to start unless UAVATAR_SECRET_KEY >= 32 chars | Done (UAV-010, tested) |
| S5b | Login CSRF / cross-site POST | Origin allow-list on all mutating requests + session-bound CSRF token | Done (UAV-004, tested) |
| S9 | Backups resurrecting deleted conversations | No automated backups yet. When added: encrypted pg_dump, 30-day expiry; on restore, re-apply deletions from an append-only `deleted conversation id` log kept outside the dump before the site reopens | Policy documented; not implemented |
| S6 | Stale session re-saving a deleted conversation | Deletion tombstone + resume-context invalidation | Open |
