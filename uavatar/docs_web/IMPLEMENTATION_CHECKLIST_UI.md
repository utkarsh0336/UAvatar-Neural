# UAvatar V1 — Implementation Checklist (file by file)

Status: UAV-001 audit, 2026-11-24, from `main` at 9978406. Resume from this file + `git log` + the shared handoff.
Legend: [ ] not started · [~] in progress · [x] done with evidence (commit + test) · ⛔ blocked (reason).

## 0. Audit findings that drive the design (evidence: code read at 9978406)

| # | Finding | Where | Consequence |
|---|---|---|---|
| A1 | The bridge is a **single-session singleton**: `STATE` (history, job, cancel, gen, reply_lang, kb_product, answer_sources, speaking_until, voice_timeline), `MIC`, `JUDGE`, `_SHOWN_AS`, `actions` pending state are module globals | `tools/bridge/nancy_bridge.py:61-75, 424, 1404, 1657`; `actions.py` | Two browser users in one bridge process would share history, cancel and language. **Not safe to multiplex.** |
| A2 | HTTP contract is localhost-only polling: `GET /health /poll /audio /mic /permissions`, `POST /chat /mic /cancel /reset /provider`; `_local_ok()` gate | `nancy_bridge.py:1461-1650` | Adapter talks to it as-is over 127.0.0.1; no bridge change needed for text turns, cancel, reset, audio pull |
| A3 | TTS audio is **pulled by the client** as PCM chunks from `/audio?job=&from=` (Unreal plays it + Speech2Face). The bridge plays nothing itself | `nancy_bridge.py:1540-1561`, `speech_worker` | Voice-only mode: the web backend pulls the same chunks and forwards them to the browser. Video mode: the assigned Unreal worker pulls them (unchanged) |
| A4 | Mic capture is local (`soundcard`/`sounddevice`) in `mic_init`; `Listener` is fed (mic, ref) frames and emits events; `FileInput` already injects audio | `listen.py:160, 1315, 1419, 1529`; `nancy_bridge.py:1982` | Browser audio = a new `StreamInput` (sibling of `FileInput`) feeding `Listener` — reuses VAD, turn-taking, barge-in, Whisper, one-voice. Local mic must be **off** in web workers |
| A5 | Whisper `stt_device: auto` → GPU medium (~+1 GB VRAM each); CPU medium ~8 s, small faster | `bridge_config.json` listening | Per-worker GPU Whisper limits concurrency on 8 GB (Unreal already ~6.4 GB). Must measure CPU-small vs GPU-medium per worker |
| A6 | Desktop actions: `open_app`, `open_link` (ask), timers/notes (allow) run **on the host PC**; presence uses the host webcam | `actions.py:29-30`, `presence_init` | Web workers must disable host actions, camera/presence and greeting-on-arrival. Security-critical |
| A7 | `--port` and `--provider` flags exist; `--if-free` dedup; config from `bridge_config.json` | `nancy_bridge.py:2106-2160` | Worker pool can start extra bridges on private ports (already done for tests on 8766) |
| A8 | Safety: emergency check before retrieval/LLM, checked dose sheet, filters in `_run_job` | `safety.py`, `_run_job` | Reused untouched by running real bridge processes — no duplicated safety logic |
| A9 | UE 5.8 ships `PixelStreaming2`; **not enabled** in `unreal/MyProject.uproject`. Desktop app polls the bridge on 8765 | engine plugins dir; uproject | Enabling it changes the desktop project → owner approval + PIE/package regression |
| A10 | No PostgreSQL, no Docker on this PC; Node 26.13, Python 3.12.10; RTX 3050 8 GB, driver 610.88 | env check | PostgreSQL install needs owner approval (system install) |

**Recommended concurrency architecture (needs owner OK — decision D-ARCH):** a *worker pool of real bridge
processes*, one per live web session, started by the FastAPI orchestrator with a new `--web-worker` flag
(no local mic/camera/presence/actions/greeting, private port, per-worker shared secret, 127.0.0.1 only).
Isolation comes from process boundaries, so the 2,164-line bridge is not refactored and the desktop path
(no flag) is byte-for-byte the same behaviour. Cost: RAM/VRAM per worker → capacity measured in phase 4.
Alternative (refactor globals into a `Session` object) is higher-risk to Nancy's tested behaviour.

## 1. Owner decisions needed (blocking items marked)

| ID | Decision | Blocks | Recommendation |
|---|---|---|---|
| D-ARCH | Worker-pool of bridge processes (above) vs refactor | Phase 3 | Worker pool |
| D-PG | Install PostgreSQL 17 locally (winget `PostgreSQL.PostgreSQL.17`, service on 127.0.0.1) | Phase 2 DB | Approve |
| D-PS | Enable `PixelStreaming2` in the Unreal project + a video worker map/launch mode | Phase 4 | Approve after phase 3; run PIE/package gates |
| D-LINK | Account linking: brief asks for it, API design defers it | Auth linking UI only | Defer (V1 ships separate identities; no email-match linking) |
| D-DOCS | Commit `docs_web/` (specs + ~20 MB images) to git, or keep untracked | Doc commits | Commit specs + new docs; keep images untracked or Git LFS |
| D-NOTIF | Notifications backend (12th table) or empty-state page | Notifications page | Empty state in V1 |
| D-MAIL | Mail delivery for verification/reset: SMTP settings, or dev "outbox" file only | Real email | Dev outbox now; SMTP when credentials supplied |
| D-OIDC | Google/Microsoft client IDs/secrets + redirect URLs | Real OIDC test | Implement + mock-provider tests now |

**Owner answers 2026-11-24:** D-ARCH = worker pool · D-PG = install PostgreSQL 17 · D-DOCS = commit the 4 specs,
not the images · D-PS = go ahead (owner: at most 3 users for now; live video per user needs its own Unreal
instance, so expected 1 live video + voice-only for the others until measured). D-LINK, D-NOTIF, D-MAIL, D-OIDC open.

## 2. Phases and files

### Phase 1 — audit & plan (UAV-001) — docs only
- [x] Ownership/repo checks; bridge/Unreal audit (§0)
- [x] `docs_web/SCREEN_MAPPING_UI.md`
- [x] this checklist; status/test/visual/setup/perf/security skeletons
- [x] desktop regression baseline: 23/23 in-process bridge test files pass at 9978406

### UAV-002 — environment
- [x] 4 supplied specs committed (5c8b3f7); images untracked
- [x] PostgreSQL 17.12, localhost only, `uavatar`/`uavatar_test`, least-privilege roles (see LOCAL_SETUP_UI.md)
- [x] PixelStreaming2 enabled, default streamer off for the desktop app (verified in `-game` log). PIE/package + 30 fps not run
- [x] Epic PS infrastructure UE5.8 built (outside repo); live Nancy streamed to a browser (1280x720, 49 fps)
- [x] Capacity measured: 1 video instance; 2 instances hang the GPU (PERFORMANCE_BENCHMARK_UI.md)
- Repo `unreal/` is a mirror of the live project `Documents/Unreal Projects/MyProject` (uproject, config, plugin
  source identical); the same two changes were applied to the live project (backups in the probe folder)
- Follow-ups for phase 4: `-NancyBridgePort=` plugin option (bridge URL hard-coded to 8765 in
  NancyBridgeLibrary.cpp:38); hide in-game panel in worker mode; 30 fps cap; signalling bound to 127.0.0.1
  (Epic's server binds all interfaces - wrap it or proxy through FastAPI); PIE/package + 30 fps desktop check

### UAV-003 — website shell + backend skeleton
- [x] `web/frontend` Vite 6 + React 18 + TS + Tailwind 3; tokens in `tailwind.config.js`; Poppins bundled (no CDN)
- [x] Sidebar (expand/collapse, persisted), routes for every mapped screen, Login (UI-01 visual), Video picker,
      Voice setup, Builder 1-6 (Coming Soon, choices disabled), Dashboard/Saved/Notifications/Help/Profile empty states
- [x] Nancy imagery cropped from the project's own render (`public/nancy-portrait.jpg`, `nancy-poster.jpg`)
- [x] `web/backend` FastAPI skeleton: env settings, problem+json errors, request id + security headers, health live/ready
      (real DB check, no detail leak), OpenAPI 3.1 at /api/v1/openapi.json
- [x] Tests: frontend 6/6 (vitest), backend 5/5 (pytest) with and without the real PostgreSQL; `npm run build` OK
- [ ] Next: UAV-004 DB models + Alembic 0001 (11 tables) + auth APIs, then auth guards in the shell

### UAV-004 — database + auth
- [x] 11 tables (`app/db/models.py`), Alembic `0001` (transactional; up/down/up verified), app role DML only
- [x] Auth API: register, verify-email, resend-verification (extra, generic 202), login (verified email required),
      logout, me, forgot/reset (revokes all sessions); users/me + preferences; Argon2id; hashed opaque tokens;
      HttpOnly SameSite=Lax cookies (Secure in production); session-bound CSRF header + Origin check; rate limits; audit
- [x] Google/Microsoft OIDC: code + PKCE S256, state (browser-bound cookie) + nonce, ID-token signature/aud/iss/exp;
      identity keyed by (provider, subject); existing email never linked. **Unverified until client IDs/secrets are set**
- [x] Frontend: auth context + route guard, login wired, register/verify/forgot/reset pages, real Profile (name,
      language, captions, reduced motion, sign out), sidebar shows the signed-in user
- [x] Tests: pytest 16/16 on real PostgreSQL; vitest 7/7; build OK; live e2e register→verify→login→me via :5173
- [ ] Visual gaps left: builder thumbnails/chips, top bar on Notifications/Help/Profile

### UAV-005 — voice sessions with the real Nancy
- [x] Bridge `--web-worker` (token, actions off, no webcam, browser audio via `listen.StreamInput`); `test_web_worker.py`
- [x] Worker pool (fresh process per session, 1 warm, max 3, ready = Whisper loaded), sessions API (create with
      Idempotency-Key, get, interrupt, end; video -> 503 + voice fallback; full -> 503 no fallback; 1 live session per user)
- [x] WebSocket events (cookie + Origin + owner; replaces older connection; mic PCM in, events + reply audio out); idle reaper
- [x] Voice UI (setup start, session screen: status, mute, stop/interrupt, transcript show/hide, end)
- [x] Real e2e (tests/e2e_voice.py, demo account, real worker): heard 1 turn, Nancy replied with voice, ~2 s question end -> first audio
- Known gaps: desktop turn merging (continuations/held parts) not replicated; audio transport benchmark (WS vs WebRTC) not run;
  per-worker RAM/VRAM not measured (each worker loads Whisper medium on the GPU); language button is informational

### UAV-006 — concurrency + measurements
- [x] Two concurrent real sessions isolated; latency, RAM, VRAM recorded (PERFORMANCE_BENCHMARK_UI.md)
- [ ] Decide GPU budget for video + voice (CPU Whisper for workers, or 1 voice worker while video is live)
- [ ] WebRTC audio benchmark (only if WS audio proves insufficient)

### UAV-007 — saved conversations
- [x] API: explicit Save (server's finalized turns, Idempotency-Key), repeat Save (expected_version), list (cursor),
      read, rename (If-Match), permanent delete (cascade; invalidates resumed sessions -> no resurrection), resume
      (bounded 20 turns via worker-only `/restore`; new turns unsaved until next Save)
- [x] UI: Save / Save again in the voice session, resumed transcript shown, Saved Conversations page (search, open,
      rename, delete with confirm, resume, load more), conversation view, Dashboard recent list
- [x] Tests: pytest 21/21 (test_conversations 2 incl. isolation + no-resurrection); real worker e2e speak -> save ->
      resume (ready, 2 turns restored) -> delete
- Backup expiry / restore reconciliation: documented in SECURITY_AUDIT_UI.md (S9)

### UAV-008 — live video Nancy
- [x] Owner option 1: worker speech recognition on the CPU (small); one talker at a time
- [x] Unreal plugin `-NancyWebWorker -NancyBridgePort` (token header, no bridge launch, session on, no panel); built
      for the live project (UBT Succeeded); repo mirror identical
- [x] Video pool (capacity 1): bridge worker + Epic signalling forced to 127.0.0.1 (`streaming/wilbur_local.cjs`) +
      offscreen Unreal (30 fps cap, screen messages off); ready = streamer registered
- [x] `GET /sessions/{id}/stream` single-use 60 s ticket; authenticated WS signalling proxy (cookie + Origin + owner +
      ticket); Epic player served under /api/v1/player (HideUI)
- [x] Video UI: live stream, captions, transcript panel show/hide, fullscreen, mute, save, end; video busy -> voice offer
- [x] Browser e2e (headless Edge, demo account): player in 23 s, 1280x720 video playing at 27 s, end releases worker
- Gaps: Unreal audio also plays on the host speakers; camera tile Coming Soon; packaged build not used (editor -game);
  Nancy's face in video depends on Speech2Face in that instance (not separately verified in the stream)

### UAV-009 — fidelity + final checks
- [x] Builder preview chips + card thumbnails; top bar on Notifications/Help/Profile; saved-conversation history panel
      beside voice and video sessions (xl screens)
- [x] Video stream: viewer hint text removed (plugin disables on-screen debug messages in worker mode; UBT Succeeded;
      verified in browser capture)
- [x] `web/backend/openapi.json` (OpenAPI 3.1, 25 paths, exported from the app) + `asyncapi.yaml`
- Open for the owner: PIE/packaged 30 fps check after the plugin change; real-mic browser voice + video run; Google/
  Microsoft secrets; SMTP. Known gaps: desktop turn merging not in website voice; Unreal audio also on host speakers;
  camera tile / language button Coming Soon; Notifications backend not built (D-NOTIF)

### Remaining
Depends: D-PG for DB tests against PostgreSQL (SQLite is **not** a substitute for the contract tests).
- [ ] `web/frontend/` Vite + React + TS + Tailwind; `src/design/tokens.css` (colours/typography from refs),
      `src/components/{Sidebar,TopBar,Button,Card,Chip,Toggle,IconButton,ComingSoon}`; routes per SCREEN_MAPPING
      Tests: Vitest + Testing Library; axe accessibility; Playwright visual at reference viewports.
      Rollback: delete `web/frontend/` (no other file touched).
- [ ] `web/backend/` FastAPI app: `app/main.py`, `app/core/config.py` (env secrets, pydantic-settings),
      `app/core/errors.py` (RFC 9457), `app/security/{csrf,cookies,rate_limit,passwords}.py` (Argon2id)
- [ ] `app/db/models/*.py` 11 tables; `alembic/versions/0001_initial.py` transactional; UUID PKs, TIMESTAMPTZ,
      constraints/indexes per Database_Design_UI §4. Tests: migration up/down on real PostgreSQL.
- [ ] `app/api/v1/{auth,users}.py`, `app/services/identity.py`, OIDC (`authlib`): state/nonce/PKCE, verified
      subject; email verification/reset tokens (hashed, single-use, expiring); dev mail outbox.
      Tests: `tests/security/*` (CSRF, fixation, revocation, enumeration, rate limits, OIDC state/nonce/PKCE with
      a mock provider, no email-match linking).
      Rollback: `alembic downgrade base`; delete `web/backend/`.

### Phase 3 — sessions, voice, events, interruption (UAV-005..007)
Depends: D-ARCH. Touches the bridge → full desktop regression gate before commit.
- [ ] `tools/bridge/nancy_bridge.py`: `--web-worker` flag only (skip mic_init/presence/greeting/actions;
      require `X-Worker-Token`; accept browser audio frames → `listen.StreamInput`). Test first: new
      `tools/bridge/test_web_worker.py` (flag off = unchanged routes; flag on = no host actions, token required).
- [ ] `tools/bridge/listen.py`: `StreamInput` (like `FileInput`) — fed 16 kHz PCM from the worker's `/audio_in`.
- [ ] `web/backend/app/services/orchestrator.py` (worker pool, per-user limits, idle expiry, release on
      disconnect), `app/adapters/nancy_bridge.py` (HTTP client: chat/poll/audio/cancel/reset),
      `app/realtime/{events,audio}.py` (WS gateway, Origin + cookie + ownership, sequence numbers, heartbeat,
      backpressure, duplicate suppression), `app/api/v1/sessions.py`.
      Tests: two concurrent sessions — separate transcripts/audio/history; interrupt cancels only own turn;
      reconnect does not double capture/playback; emergency phrase still first.
- [ ] Audio transport benchmark (WS PCM vs WebRTC audio) → PERFORMANCE_BENCHMARK_UI.md before finalising.
- [ ] Frontend: `VoiceSetup`, `VoiceSession`, `TranscriptPanel`, `ControlDock`, mic permission states.

### Phase 4 — private Nancy video, fullscreen, capacity (UAV-008..009)
Depends: D-PS. Unreal change → PIE + packaged 30 fps check.
- [ ] Unreal: PixelStreaming2 enabled for a *video worker* launch (separate process, `-PixelStreamingURL`,
      bridge port argument) without changing the desktop app's default behaviour.
- [ ] Signalling server (Epic's, local) behind the backend: short-lived session-bound token; `GET /sessions/{id}/stream`.
- [ ] Capacity manager: video workers = measured max (likely 1 on RTX 3050 with the desktop app closed);
      full → `503 AVATAR_CAPACITY_UNAVAILABLE {fallback_available:true}` → voice-only offer.
- [ ] Frontend: `VideoSession`, Fullscreen API, captions bar, panel show/hide states.

### Phase 5 — saved history, resume, delete, remaining UI (UAV-010..011)
- [ ] `app/api/v1/conversations.py`, `app/services/conversation.py`: explicit Save of finalized server-side turns
      (idempotency, `expected_last_turn_id`), list (cursor), read, rename (If-Match), delete (invalidate resume
      contexts, tombstone check so stale sessions cannot re-save), resume (bounded last N turns → bridge history
      via a worker-only `/restore` route).
- [ ] Frontend: history panel, `/conversations`, Dashboard, Profile/preferences, Notifications empty state, Help,
      Builder 1-6 Coming Soon.
- [ ] `web/backend/openapi.yaml` (exported), `asyncapi.yaml`; contract tests.

### Phase 6 — end-to-end QA
- [ ] Two simultaneous authenticated browsers (Playwright, two contexts), real mic (fake-media WAV + one real
      manual run), Nancy rendering; visual comparison per UI_VISUAL_QA.md; desktop gates; docs updated.

## 3. Reuse points (do not duplicate)
STT/VAD/turn-taking/barge-in: `listen.Listener` · LLM + safety + RAG + filters: bridge `_run_job` via `/chat` ·
TTS/voice/gestures plan: bridge `speech_worker` via `/audio` · Lip-sync/expressions: Unreal NancyBridge (video
mode only) · Language behaviour (LANG-001..004): bridge, per worker process.

## 4. Rollback notes
Everything new lives under `web/` and `docs_web/`. Bridge/Unreal changes are additive behind `--web-worker` /
a separate launch mode, each in its own commit, so `git revert <commit>` restores the desktop path.

### UAV-017 - microphone, camera awareness, status indicator
- [x] Mic: picker, headset first, webcam never, disconnect notice (no switching), call-style AEC/NS/AGC, proper
      16 kHz resampling, playback compressor for even loudness. STT model unchanged (CPU small, owner option 1)
- [x] Camera: button on/off, preview tile, device choice, frames to worker memory only, stops on off/end
- [x] Visual awareness: YuNet presence + gemma3:4b description on visual questions (local, CPU)
- [x] Indicator from real VAD/ASR/LLM/TTS events
- [x] Tests: test_web_worker (camera) pass; desktop gate 24/24; pytest 33/33; vitest 15/15; e2e full 12/12 + camera 6/6
- Limits: STT accuracy limited by CPU `small` Whisper (GPU medium conflicts with live video); first visual answer after
  a cold start ~17 s; fake-camera e2e cannot prove description quality with a real person (real camera: 1 face found)

### UAV-022 - "Microphone could not start (Could not start audio source)"
- Root cause (reproduced): the video worker's Unreal played to "Headphones (Rockerz 558)" (Bluetooth stereo mode); while
  it held that, the browser could not open "Headset (Rockerz 558)" (mic mode) - NotReadableError. Also: the permission
  probe opened the Windows default mic (the webcam's), and the C270 mic had been re-enabled in Windows.
- [x] Plugin worker mode moves Unreal's output to a silent device (`NANCY_AUDIO_DEVICE`, default "Realtek Digital
      Output"); Nancy's voice still reaches the browser via WebRTC (stats: energy 0.059) and no longer plays on the PC
- [x] One capture pipeline (`openMicrophone`), never the default/webcam device; permission probe via "communications";
      brief retry of NotReadableError (Bluetooth mode switch); start cancelled cleanly if the page closes meanwhile
- [x] Reconnects by itself when the headset comes back (devicechange), no reload; live mic-level meter
- [x] C270 mic disabled in Windows again
- Real headset in Edge: voice page and video page + camera open the mic with no error (was failing). e2e full 12/12,
  camera 7/7 (headed); pytest 34/34; vitest 15/15
- Not changed: Whisper stays CPU `small` (owner option 1); browser SpeechRecognition rejected - cloud service (audio
  leaves the PC) and it cannot choose the headset (always the default device)
- Needs the owner: speak through the headset to judge recognition accuracy (cannot be tested without a person)

### UAV-023 - review fixes
- [x] Camera note tells Nancy she has a live camera view (she had answered "text-based"); late description -> she says
      she can see but asks to hold still; vision model warmed up when the camera turns on. e2e: "Ah, yes, I can see you"
- [x] Plugin: named silent output, else any non-headset output; none -> log marker -> backend `session.notice`
      "Video audio device missing" on the video page (no silent return of the mic error). UBT Succeeded
- [x] vitest: busy-mic retry opens on the 3rd try; ended mic + device change -> mic.restored (17/17)
- Known: first visual question within ~15 s of turning the camera on can miss details (vision model still loading);
  `deviceId: 'communications'` permission hint is Chrome/Edge-only (other browsers prompt for the default mic, closed at once)

### UAV-024 - review fixes
- [x] Stage directions in first person / longer ("*I smile and look ... *", "(I nod)") removed before showing or
      speaking (test_review cases failed on the old filter, pass now; real speech "I smile when..." kept)
- [x] Vision: one background look at a time (a timed-out request kept running in Ollama and queued every later one);
      description reused for 60 s. Real C270, cold: Q1 3 s after camera on -> no details (9 s); Q2/Q3 -> no details;
      Q4 -> described. Measured cost: ~12 s CPU per NEW frame (3.5 s only for the same image). Limit: CPU gemma3;
      a faster vision model (e.g. moondream) or GPU vision while no video runs would need owner approval
- [x] Backend reads only the new part of the Unreal log; test writes the marker into a fake log -> session.notice (35/35 x3)

### UAV-025 - vision correctness
- [x] Looks are general (person, clothing/colours, held items, background), timed by frame, reused <=15 s; a question
      after a running look started gets a fresh look of the newest frame. test_web_worker pass
- Real C270 with gemma3 on CPU: 0/4 questions described within 9 s (each new frame ~12 s) - needs a faster vision
  model (owner decision: moondream vs GPU when no video)

### UAV-026 - faster vision (owner chose moondream)
- [x] Website workers describe camera frames with `moondream` (Ollama, 1.7 GB, CPU; env NANCY_VISION_MODEL); desktop
      Nancy untouched. Short prompt + repeat penalty + repeat cleanup; no ethnicity/age/identity guesses
- Real C270: 3/3 questions described, 3.9-5.6 s each (gemma3 CPU was 0/4 within 9 s); reuse <=15 s
- Desktop gate 24/24; test_web_worker pass

### UAV-027 - "Microphone reconnected" but no voice captured
- Measured with the real headset in Edge (instrumented every stage): AudioContext running, track live/unmuted,
  but 0 audio frames, 0 bytes sent, 0 bytes at the server. A bare capture (no app code) of "Headset (Rockerz 558)"
  gives exact digital zeros and Edge ends it after 15 s; the C270 webcam mic gives normal sound. Native capture of the
  headset hangs. Root cause: the Bluetooth headset's microphone link delivers no audio on this PC (device/OS level).
  Google voice search works because the Windows default microphone is the webcam's.
- [x] App: one shared capture (no open/stop/reopen flap on Bluetooth), AudioContext kept running, playback on the
      headset's call output when Windows exposes one, "Reconnected" only after real (non-zero) sound arrives,
      a clear "microphone is sending no sound" message after 4 s of none, waveform only while sound is detected,
      per-stage diagnostics (window.__uavatarMic.stats(), session audio rx/to-worker bytes)
- vitest 18/18; e2e full 12/12; pytest 35/35
- Owner: re-pair / power-cycle the headset (Windows Bluetooth settings) and confirm Windows Sound > Input shows its
  level moving; the C270 microphone was found re-enabled in Windows again

### UAV-030 - voice dropouts, false "microphone disconnected", interruptions
- Root causes: (1) a Bluetooth mode switch briefly MUTES the mic track and the page treated 3 s of mute as a
  disconnect; (2) chunks were scheduled with a 50 ms lead, so any late chunk left a gap and later timing drifted;
  (3) website workers kept the desktop's echo guard (Nancy speaking = raised barge-in bar) although browser audio is
  echo-cancelled - genuine interruptions waited until she finished; (4) any speech_start (cough/click) stopped her
- [x] Mute is not a disconnect (only "ended"); adaptive playback buffer (0.3 s lead, +50 ms per underrun up to 0.6 s,
      per reply; never in the past, never overlapping; underruns/playedChunks in mic stats)
- [x] Worker mode: no echo-guard on barge-in (desktop unchanged); voice barge-in needs 0.6 s of continuous speech
- Real worker, real server: long answer (~30 s) played to the end with no interruption; genuine "Stop..." at 15.1 s ->
  speech 16.2 s -> Nancy stopped 18.0 s -> new answer 26.2 s. vitest 19/19, pytest 36/36, desktop gate (see commit)
- Video mode: audio and lip-sync are produced together by Unreal and kept in sync by WebRTC (unchanged)
- Known: a Bluetooth headset switches to call quality while its mic is in use (Windows limit)

### UAV-031 - review fixes
- [x] Echo guard per microphone: the browser reports the mic type (`mic.info`); headset -> guard off (fast barge-in),
      speakers/room mic -> guard on (Nancy cannot interrupt herself if browser echo cancellation is imperfect)
- [x] Tests: barge-in 0.3 s cough -> no stop, 0.7 s speech -> one stop (pytest 37/37); playback buffer run-dry counted
      and lead grows, new reply not counted (vitest 20/20); test_web_worker echo-guard checks; desktop gate 24/24
- Real server: headset "Stop" -> stopped after 2.4 s; room mic (guard on) -> 4.4 s. Speaker-playback self-interruption
  not tested acoustically (guard stays on for that case)

### UAV-033 - no spoken stage directions; faster speech recognition (website)
- [x] Whole sentences that only narrate her own gesture ("I look directly at the camera and smile.", "I smile warmly.",
      "I nod.") are removed before captions and voice; real speech kept ("I smile when I hear that.", "I wave goodbye
      to ..."). Camera note tells her never to describe her own actions. test_review: 4 new cases failed first, pass
- [x] Website workers (English sessions): English reading first; if sure (>= 0.8) the ~1 s language check is skipped
      (Hindi sessions keep the full check). Model stays loaded (unchanged)
- Benchmark `tools/bridge/stt_web_bench.py` (37 clips, Whisper small CPU): English 2.24 s -> 1.32 s per turn, same WER
  (en 0.080, en_in 0.039); Hinglish now read as faithful English meaning instead of garbled Devanagari
- Live worker: "2.9 s of audio read in 1.2 s" (was ~2.4 s); text-ready after speech end 1.9-2.6 s (earlier run
  1.6-1.8 s) - still dominated by the end-of-turn hold-word pass and CPU shared with TTS/LLM. Not done: incremental
  transcription, reusing the hold-word pass (needs care not to cut turns)
- Desktop gate 24/24; test_listen 8/8; test_stt; test_web_worker pass

### UAV-034 - one reading per short turn
- [x] A turn up to 6 s is read whole at full quality at the pause (its end still shows any "and/um" hold word); the
      final reading reuses it when only silence followed (inline + background). test_listen I: short question read
      once (passes 2 -> 1, 4.4 s -> 2.2 s); E "pause after 'and'" still one turn; 9/9; background suite pass
- Live worker: text ready 1.8-1.9 s after speech end for a 4.3 s question (~ floor: 0.75 s end pause + ~1.1 s read);
  a turn spoken while Nancy talks 3.8-4.0 s (CPU shared with her TTS/LLM). Lower needs a shorter end pause (risk of
  cutting people off) or GPU recognition (owner decision)

### UAV-035 - interruption turns slower after UAV-034
- Measured 5+5 interruptions: before 6a268cc 2.7-3.5 s (avg 3.1), at 1807ca9 4.0-5.6 s (avg 4.4) - real regression.
  Cause: a turn with parts already read while the person talked ("Stop." ...) is joined from those parts at the end,
  so the whole-turn reading could never be reused - it was a wasted extra pass. Fix: whole reading only when no part
  was read. test_listen 9/9, background, voice-lock, STT pass
- Re-measurement after the fix was invalid: an Unreal instance (not from the tests) was running, CPU 90 % - pending
  a quiet machine
- Re-measured on a quiet machine (no Unreal, CPU 5 %), 5 interruptions each: 9a84c16 (before UAV-034) 3.2 2.8 3.8 3.0
  3.5 s (avg 3.3); 4338247 (fixed) 2.5 2.6 2.9 2.9 2.9 s (avg 2.8) - target <= 3.1 s met. test_whole_read.py fails
  on 1807ca9, passes now. Earlier readings were skewed by a live video session running at the same time

### UAV-036 - ElevenLabs voices + Groq language model with local fallback
- [x] Groq (openai/gpt-oss-120b, validated live: first words 0.43 s) answers on website workers when GROQ_API_KEY is set;
  local Ollama answers if Groq fails before its first words (key/credit error -> Groq paused 5 min, other errors 60 s,
  then retried by itself). Desktop unchanged. Groq rejects Python's default User-Agent (403) -> bridge sends its own
- [x] Voices Anika (Indian English) / Jade (American English) (UAV-037, were Maya / Jessica): separate ElevenLabs key + voice id env vars per voice
  (different accounts OK). Any failure -> local Kokoro look-alike (hf_alpha / af_heart) for that sentence; hard errors
  (401/402/403/404/422) pause that voice 30 min, others 60 s; voices independent
- [x] Picker on Voice setup, Voice chat and Video chat; saved per user (user_preferences.voice, migration 0002);
  mid-call switch applies from the next sentence (WS voice.set -> worker /voice), no overlap
- [x] Keys only in C:/NancyData/uavatar/ai.env (outside git); web/backend/.env.example placeholders; /providers shows
  status without secrets
- [x] test_providers.py 15/15 (both voices, switching, 402, missing key, Groq invalid key, pause/auto-restore, no
  mixed answers); pytest 37/37; vitest 21/21; test_web_worker, test_whole_read, test_listen, test_voice_lock pass
- [ ] BLOCKER: both ElevenLabs keys get HTTP 402 "paid_plan_required" (free plan cannot use library voices via API) -
  local voices speak until a paid plan or own (non-library) voices are used

### UAV-037 - voices Anika (Indian English) + Jade (American English)
- [x] Maya/Jessica replaced by Anika/Jade everywhere (picker on Voice setup, Voice chat, Video chat; bridge; prefs);
  migration 0003 keeps saved choices (maya->anika, jessica->jade). One shared ELEVENLABS_API_KEY (per-voice key optional override); keys in web/backend/.env (git-ignored)
- [x] API check: both keys valid with free credits (1 built-in-voice "Hi" each = 1 credit); keys lack user_read/voices_read
- [x] Owner-created voices (free plan) in web/backend/.env: Anika + Jade real TTS via ElevenLabs OK (2026-11-26); library voices gave 402
- [x] Fallback to local hf_alpha / af_heart verified on 401 (missing permission) and 402 (library voice)
- [x] test_providers 15/15; pytest 37/37; vitest 21/21; build; test_web_worker pass; live fallback both voices OK
- [x] Live browser e2e (Edge, real workers, backend with web/backend/.env): voice chat, save/open/resume/delete pass;
  video chat: live Nancy 1280px, Nancy replied in Jade via ElevenLabs (worker log). full_e2e.js no longer passes when
  only the user's lines appear (a looping WAV with no pause made Unreal merge turns - test needs a pause after the question)

### UAV-038 - "Live video is busy" after ending a call that was still starting
- [x] Cause: End (or leaving the page) during Nancy's ~25 s start found no worker to release; Unreal then finished
  starting and kept the only video slot forever. Fix: LiveSession.start releases the worker when the session was
  ended meanwhile, and on a failed start. test_ending_while_starting_releases_the_video_slot fails before, passes after;
  pytest 38/38; browser: End 4 s into startup -> no Unreal 45 s later, next video call starts, normal End frees it
- [x] UAV-038b: the slot was still held until the ended call's Unreal finished booting (~25 s), so an immediate new
  call still said "busy". End now cancels the start-up and kills the half-started bridge/signalling/Unreal before it
  returns (WorkerPool.spawn + VideoPool.acquire clean up on cancel). Test fails on UAV-038, passes now; pytest 38/38;
  browser: End 4 s into start-up -> Start at once -> live video in 20 s; End -> Start at once -> live video; no Unreal left

### UAV-039 - video call: "Microphone disconnected" with the Bluetooth headset, browser sent 0 bytes
- [x] Measured (live counters): browser->backend 0 bytes for a whole 80 s video call; mic track ended. Cause: the player
  started first and played Nancy on the headset's stereo output; the headset left headset mode and the mic ended, and
  reconnect waited for a device change that never came. Fix: mic opens first, player starts muted, audio moved to the
  hands-free output after the first frame, then unmuted; a lost mic retries every 2 s. Browser e2e: live video,
  player unmuted, Nancy replied; vitest 21/21; build. Real-headset check by owner pending

### UAV-040 - ElevenLabs voice crackles / breaks up
- [x] Measured: ElevenLabs audio ~12 dB hotter than Kokoro (RMS 0.25-0.33 vs 0.076, peaks at full scale, clipping) and
  our expressive settings (style 0.3 + speaker boost) added ~340 glitch jumps/s (calm settings: 43/s). The browser
  compressor / Unreal mixer then distorted it. Fix: calm settings (stability 0.5, similarity 0.75, style 0, no speaker
  boost) + each sentence brought to Kokoro level (RMS 0.09, peak <= 0.8) + 10 ms fades. After: Anika peak 0.46 / Jade
  0.31, RMS 0.09, 0 clipping, 0 jumps/s. test_providers ALL PASS (2 new checks); test_web_worker pass; live voice e2e
  Anika via ElevenLabs pass

### UAV-041 - Nancy audible on headset or speakers; video stays unmuted (review fix list)
- [x] Speaker dropdown next to Microphone in Voice AI setup (remembered, uavatar.speaker). Automatic (default): headset
  if connected (a Bluetooth headset whose mic is in use -> its hands-free output, never its stereo output), otherwise
  the Windows default (speakers). A chosen speaker wins; choosing the in-use headset's stereo output maps to its
  hands-free output. Used for voice (AudioContext sink) and video (player setSinkId). Speakers load even when only a
  webcam mic exists. vitest 27/27 (6 new routing cases)
- [x] Video: Nancy kept unmuted for the whole call (checked every 0.5 s); "Tap to hear Nancy" if the browser blocks
  sound. Browser e2e: unmuted at start and still unmuted later, Nancy replied; real-device dropdown lists the speakers
- [x] UAV-041b (review Low x2): the silent "Digital Output" (video workers' Unreal device) is hidden from the Speaker
  list and a remembered one falls back to automatic; "same device as the mic" = same groupId or the same non-empty
  bracketed name (names without brackets never match). vitest 29/29 (2 new cases); build OK

### UAV-042 - video chat: Nancy silent on the speakers (owner report)
- [x] Measured in a live video call: her audio arrived over WebRTC (inbound audio bytes 600 -> 108 k while she spoke) but
  the Pixel Streaming player plays it through its own hidden <audio> element (pixelStreaming.webRtcController.
  streamController.audioElement), which StartVideoMuted (UAV-039) left muted + paused; the <video> has no audio track,
  so unmuting it did nothing. Fix: the video page routes that audio element to the chosen output, unmutes and plays
  it for the whole call; "Tap to hear Nancy" covers it too. Re-probe: audio element unmuted + playing, played-out audio
  energy 0 -> 0.039. vitest 29/29; build
- [x] UAV-042b (review): logic moved to lib/nancyAudio.ts (findNancyMedia + keepAudible) with 6 repeatable tests on a
  fake player (hidden audio muted+paused -> unmuted, played, routed to the chosen speaker; routed once; blocked sound
  -> tap; fallback to any <audio> in the frame; one warning when none). Main test fails with the old video-only
  behaviour (mutation check: 2 fail), passes now. Player path pinned to the UE 5.8 Pixel Streaming frontend. Tap button
  decided once per pass (no flicker). vitest 35/35; build; live re-probe: audio unmuted + playing
