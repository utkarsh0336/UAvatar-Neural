# UAvatar V1 — Project Status

Updated: 2026-11-24 (UAV-001). "Completed" requires functional **and** visual evidence (commit, tests, QA capture).

| ID | Feature | Status | Evidence / blocker |
|---|---|---|---|
| UI-01 | Login / authentication | In Progress | Email/password complete + tested (UAV-004); Google/Microsoft built, awaiting secrets; Phase 2; real OIDC needs D-OIDC credentials, real email needs D-MAIL |
| UI-02 | Nancy live video | In Progress | Live in the website (UAV-008 browser e2e: 1280x720 video); owner check pending; Feasibility proven 2026-11-24 (real Nancy streamed to Edge); capacity 1 video session; website integration in phase 4 |
| UI-03 | Voice conversation | In Progress | Works end to end with the real Nancy (UAV-005); browser mic test by owner pending; benchmark pending |
| UI-04 | Live transcript / captions | In Progress | Voice transcript panel live (UAV-005); video captions with UI-02 |
| UI-05 | Microphone controls | In Progress | Mute, stop/interrupt, permission errors (UAV-005) |
| UI-06 | Saved conversations / resume | In Progress | Save/list/read/rename/delete/resume built and tested (UAV-007); owner UI check pending |
| UI-07 | Fullscreen avatar | In Progress | Fullscreen button on the video stage (UAV-008); owner check pending |
| UI-08..12 | Builder / customization / multi-avatar | Coming Soon | Six-step flow built with disabled choices (UAV-003); thumbnails need authorized imagery |

## Desktop regression baseline (main @ 9978406, before any UAvatar change)
All 23 in-process bridge test files pass (2026-11-24, each run as `python test_x.py` from tools/bridge, rc=0; slowest test_listen_background 163 s). Live-bridge tests (test_bridge,
test_conversation, test_models, test_voice_e2e) not run in UAV-001 (need a running bridge; no code changed).

## Unverified integrations
Google OIDC, Microsoft OIDC, SMTP mail, Pixel Streaming, multi-worker capacity, WebRTC audio — all unverified.

## Local end-to-end (this PC) - 2026-11-25
`web/frontend/e2e/full_e2e.js` (headless Edge, microphone = recorded question, real Nancy workers, demo account):
12/12 pass, twice in a row - sign in; voice: Nancy hears the question and replies; Save; End; saved list; open
(messages shown); Resume (earlier lines shown); permanent delete; video: live Nancy 1280x720 plays, hears the
question and replies; End. Screenshots: C:/NancyData/uavatar/qa/e2e_voice.png, e2e_video.png.
Run: `node web/frontend/e2e/full_e2e.js <question.wav> <capture dir>` (needs `playwright-core`, servers on :8000/:5173).
Still owner-only: a real microphone + speakers check by a person.

Microphone quality (UAV-013, 2026-11-25): browser capture now uses echo cancellation, noise suppression, auto gain
and voice isolation like a video call, resamples to 16 kHz properly (was dropping samples - distorted speech), and
picks a headset/external mic automatically (Voice setup has a picker; webcam mics are never listed). The Logi C270
webcam microphone is disabled in Windows (Device Manager -> Audio inputs -> right-click -> Enable to undo).
Nancy's voice: already Kokoro `af_heart` (its best-rated voice); unchanged. e2e 12/12 after the change.

## Public launch tracker (owner plan 2026-11-25)
Nancy runs on the Windows GPU PC; the Vercel site (https://uavatar-ai-nancy.vercel.app) is the public front door.

| Step | What | Status | Who |
|---|---|---|---|
| P1 | Code: Vercel forwards live calls to the PC; shared Neon accounts; direct voice WSS with single-use ticket; 15 min/user/day | Done in code (UAV-011, pytest 32/32, vitest 10/10); not deployed | Claude Code |
| P2 | Put the Neon runtime database URL into the PC's private env file | Waiting | Owner (copy from Vercel/Neon) |
| P3 | Turn on Tailscale Funnel for the PC runtime (public HTTPS) | Waiting for owner OK | Owner OK, then Claude Code |
| P4 | Set Vercel env `UAVATAR_LIVE_RUNTIME_URL` + `UAVATAR_LIVE_WS_BASE`, redeploy | Waiting | Owner / Codex (Vercel team access) |
| P5 | Public voice test from another network (phone on mobile data) | Not started | Owner |
| P6 | Public video: choose TURN provider, enable video | Not started | Owner decision |
| P7 | Move Nancy to AWS G5 Windows GPU server (request GPU quota now) | Not started | Owner |
