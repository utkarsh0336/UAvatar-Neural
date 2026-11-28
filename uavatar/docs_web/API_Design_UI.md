# UAvatar — API Design (UI Platform)

**Status:** Approved design decisions; contracts proposed for implementation, not yet implemented  
**Backend:** FastAPI (new web adapter)  
**Documentation:** OpenAPI 3.1 for HTTP; AsyncAPI for real-time WebSocket events  
**Deployment:** Windows 11 local first; public deployment later  
**Repository:** `AI-Avatar/web/`  
**Related:** `System_Design_UI.md`, `Database_Design_UI.md`, `PRD_UI.md`

## 1. Final decisions and boundaries

| ID | Decision | Contract |
|---|---|---|
| API-01 | Framework | FastAPI in `web/backend`, not a rewrite of the Nancy bridge |
| API-02 | API style | Versioned REST `/api/v1`, WebSocket events, WebRTC video |
| API-03 | Video exhaustion | Offer **independent voice-only session** when no isolated Unreal video worker is available |
| API-04 | Browser audio | **Benchmark** binary WebSocket PCM versus WebRTC audio; no final transport chosen |
| API-05 | Documentation | OpenAPI 3.1 + AsyncAPI, generated/validated against implementation |
| API-06 | Authentication | Public email/password signup; Google and Microsoft OIDC |
| API-07 | Conversation retention | Save only by explicit user action; resume bounded previous context |
| API-08 | Deletion | Permanent deletion from active storage; backup policy separate |
| API-09 | Concurrency | Per-user and per-session isolation; actual GPU capacity unverified |

**Existing components:** Python Nancy bridge (`tools/bridge/`), faster-whisper, Ollama, Kokoro, Unreal NancyBridge and Speech2Face. Keep these private and reuse their tested behavior. The existing bridge is not known to provide safe concurrent browser sessions; this requires a new isolation adapter and tests.

```mermaid
flowchart TD
  B[React + TypeScript Browser] -->|HTTPS REST| F[FastAPI Web Backend]
  B <-->|WSS: control + transcripts; audio candidate| W[Real-time Gateway]
  B <-->|WebRTC: private video and playback| P[Pixel Streaming Gateway]
  F --> A[Auth + User Service]
  F --> C[Saved Conversation Service]
  F --> O[Session Orchestrator]
  A --> D[(PostgreSQL)]
  C --> D
  O --> E[Ephemeral Isolated Session State]
  O <--> W
  O --> N[Existing Nancy Python Bridge]
  N <--> U[Unreal NancyBridge + MetaHuman]
  U --> P
```

## 2. Common API conventions

- All routes below are **proposed V1 contracts**, not claims about existing endpoints.
- JSON over HTTPS; timestamps in ISO-8601 UTC; IDs as UUID strings; `snake_case` JSON field names.
- Cookie-backed server session; `HttpOnly`, `Secure` in HTTPS deployments, appropriate `SameSite`; CSRF token required for mutating browser requests. Never expose session secrets to JavaScript.
- `GET` is side-effect-free; POST creation returns `201`, deletion returns `204`, accepted asynchronous work may return `202`.
- Pagination: `limit` (1–100) and opaque `cursor`, response `{items, next_cursor}`. Do not expose another user's existence through error messages.
- `Idempotency-Key` required for creation of live sessions and explicit saves; deduplicate within a defined TTL. Use `If-Match`/`version` for concurrent conversation edits.
- Error format: `application/problem+json` (RFC 9457), with stable `code`, `request_id` and optional safe `field_errors`.
- No raw microphone audio, full transcript, medical details, password, token or OIDC code in request logs.

### Standard example error

```json
{
  "type": "about:blank",
  "title": "Avatar capacity unavailable",
  "status": 503,
  "code": "AVATAR_CAPACITY_UNAVAILABLE",
  "detail": "Video capacity is full; voice-only mode is available.",
  "request_id": "req_example"
}
```

## 3. Authentication and user APIs

| Method | Path | Auth | Request / response essentials |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Public | `{email,password,display_name}` → `201 {user_id,verification_required}` |
| POST | `/api/v1/auth/login` | Public | `{email,password}` → `200 {user}` + session cookie; require verified email by policy |
| GET | `/api/v1/auth/google/start` | Public | Begin OIDC code + PKCE, state/nonce; redirects |
| GET | `/api/v1/auth/google/callback` | Public | Validate provider code/state/nonce; establish session; redirect |
| GET | `/api/v1/auth/microsoft/start` | Public | Begin OIDC code + PKCE |
| GET | `/api/v1/auth/microsoft/callback` | Public | Validate provider response; establish session |
| POST | `/api/v1/auth/verify-email` | Public | `{token}` → `204`; single-use expiring token |
| POST | `/api/v1/auth/forgot-password` | Public | `{email}` → `202` generic response (prevent enumeration) |
| POST | `/api/v1/auth/reset-password` | Public | `{token,new_password}` → `204`; revoke relevant sessions |
| GET | `/api/v1/auth/me` | Session | `200 {id,email,display_name,email_verified}` |
| POST | `/api/v1/auth/logout` | Session | `204`; revoke session and clear cookie |
| GET | `/api/v1/users/me` | Session | `200 {id,email,display_name,created_at}` |
| PATCH | `/api/v1/users/me` | Session + CSRF | `{display_name}` → updated profile |
| GET | `/api/v1/users/me/preferences` | Session | Language, captions, reduced-motion settings |
| PATCH | `/api/v1/users/me/preferences` | Session + CSRF | Validated partial preference update |

**Account linking:** Optional future endpoints must require fresh authentication and verified ownership of both identities; never link Google/Microsoft solely by matching email. Passwords use Argon2id. Enforce rate limits and bot-abuse controls on public signup and recovery. Email delivery provider is implementation-configurable.

## 4. Saved conversation APIs

| Method | Path | Auth | Request / response essentials |
|---|---|---|---|
| GET | `/api/v1/conversations?limit=20&cursor=...` | Owner | `200 {items:[{id,title,version,updated_at}],next_cursor}` |
| POST | `/api/v1/conversations` | Session owner + CSRF | `{avatar_session_id,title?,expected_last_turn_id?}` + idempotency → `201 {id,version,saved_at}`; **explicit Save only** |
| GET | `/api/v1/conversations/{conversation_id}` | Owner | `200 {id,title,version,messages:[{id,sequence_number,role,content,language,created_at}]}`; paginate messages for large histories |
| PATCH | `/api/v1/conversations/{conversation_id}` | Owner + CSRF | `{title}` with `If-Match` → `200 {id,title,version}` |
| DELETE | `/api/v1/conversations/{conversation_id}` | Owner + CSRF | `204`; invalidate active resume contexts and delete saved data transactionally |
| POST | `/api/v1/conversations/{conversation_id}/resume` | Owner + CSRF | `{mode:"voice"|"video"}` → `201` session response; restore bounded context |
| POST | `/api/v1/conversations/{conversation_id}/save` | Owner + CSRF | `{avatar_session_id,expected_version,expected_last_turn_id?}` + idempotency → `200 {id,version,saved_at}`; **explicit Save updates** |

A save must take a consistent snapshot of finalized turns belonging to the authenticated session; never accept arbitrary client-authored assistant turns as authoritative history. When the user resumes, new turns stay ephemeral until another explicit Save. A saved transcript does not imply permanent global AI memory.

### Explicit save and resume

```mermaid
sequenceDiagram
  actor U as User
  participant UI as React
  participant API as FastAPI
  participant DB as PostgreSQL
  participant N as Nancy Bridge
  U->>UI: Start voice/video session
  UI->>API: POST /sessions
  API->>N: Allocate isolated AI context
  N-->>UI: Captions and replies via gateway
  Note over API,N: Unsaved turns remain ephemeral
  U->>UI: Click Save
  UI->>API: POST /conversations
  API->>DB: Atomic saved snapshot
  DB-->>UI: Conversation ID + version
  U->>UI: Resume saved conversation
  UI->>API: POST /conversations/{id}/resume
  API->>DB: Check owner + load history
  API->>N: Restore bounded context
  U->>UI: Continue speaking
  Note over UI,DB: Additional turns require another Save
```

## 5. Live session and streaming APIs

| Method | Path | Auth | Request / response essentials |
|---|---|---|---|
| POST | `/api/v1/sessions` | Session + CSRF | `{mode:"voice"|"video",avatar_id:"nancy"}` + idempotency → `201 {id,mode,status,events_url,stream?}` |
| GET | `/api/v1/sessions/{session_id}` | Owner | `200 {id,mode,status,started_at,capabilities}` |
| POST | `/api/v1/sessions/{session_id}/interrupt` | Owner + CSRF | `{turn_id?}` → `202`; stop current response only |
| POST | `/api/v1/sessions/{session_id}/end` | Owner + CSRF | `204`; release ephemeral state and worker |
| GET | `/api/v1/sessions/{session_id}/stream` | Owner | `200 {status,signaling_url,short_lived_token,expires_at}` only for allocated video session |
| GET | `/api/v1/health/live` | Internal / controlled | Liveness, no sensitive runtime details |
| GET | `/api/v1/health/ready` | Internal / controlled | Readiness, database and adapters summarized without secrets |

Session lifecycle: `starting → ready → active → ending → ended`, with `failed` as a terminal state. Video allocation failure returns **voice-only offer** (not a silently shared video stream); UI explicitly accepts voice mode. A `503 AVATAR_CAPACITY_UNAVAILABLE` may be used for video requests with `fallback_available:true`, while a separate `POST /sessions` with `mode:"voice"` starts the fallback.

```mermaid
flowchart TD
  A[POST video session] --> B[Authenticate + reserve session]
  B --> C{Isolated Unreal worker available?}
  C -->|Yes| D[Allocate private worker]
  D --> E[Return scoped stream credentials]
  E --> F[WebRTC Nancy session]
  C -->|No| G[Offer voice-only mode]
  G --> H{User accepts?}
  H -->|Yes| I[Start independent voice session]
  H -->|No| J[End attempt]
```

**Critical validation:** One RTX 3050 cannot be assumed to serve multiple independent Unreal video sessions. Voice-only concurrency also requires isolated STT/LLM/TTS state and performance benchmarks; the existing bridge's local microphone and global state assumptions must be audited before exposing multi-user APIs.

## 6. Real-time event protocol (AsyncAPI)

**Candidate channel:** `wss://<host>/api/v1/sessions/{session_id}/events` (local `ws://` only in trusted development). Authenticate using the existing cookie/session, verify `Origin`, enforce CSRF-equivalent WebSocket handshake protection and ownership. Do not place bearer secrets in URL query strings. Each event has `{type, schema_version:1, session_id, turn_id?, event_id, timestamp, payload}`; strictly validate sizes and allowed transitions.

| Event | Direction | Payload essentials |
|---|---|---|
| `session.ready` | Server → Browser | `mode`, `capabilities` |
| `audio.start` | Browser → Server | `format`, `sample_rate_hz`, `channels` (only if WebSocket audio wins benchmark) |
| `audio.chunk` | Browser → Server | Binary framed PCM; `session_id`, sequence, timestamp in frame header |
| `audio.stop` | Browser → Server | `turn_id` |
| `transcript.partial` | Server → Browser | `turn_id`, `text`, `language`, `revision` |
| `transcript.final` | Server → Browser | `turn_id`, `text`, `language` |
| `assistant.thinking` | Server → Browser | `turn_id` |
| `assistant.response` | Server → Browser | `turn_id`, `text`, `language` |
| `assistant.speaking` | Server → Browser | `turn_id` |
| `assistant.finished` | Server → Browser | `turn_id` |
| `session.interrupt` | Browser → Server | `turn_id`, `reason?` |
| `session.interrupted` | Server → Browser | `turn_id` |
| `session.error` | Server → Browser | `code`, `retryable`, `message` (sanitized) |
| `session.heartbeat` | Both | `last_event_id?` |

**Delivery rules:** Events are scoped to one session and user; enforce monotonic per-session ordering or sequence numbers, bounded buffers/backpressure, heartbeat/idle timeout, explicit reconnect behavior, and duplicate suppression. Partial transcripts are replaceable drafts; final transcript events are immutable per turn. Audio must not be delivered to another session. If WebRTC audio wins, omit `audio.*` transport frames from the production WebSocket and retain WebSocket control/transcripts.

```mermaid
sequenceDiagram
  actor User
  participant Browser
  participant Gateway as FastAPI WS Gateway
  participant AI as Nancy Bridge
  participant Unreal as Unreal / Pixel Streaming
  Browser->>Gateway: Authenticated session events handshake
  Gateway-->>Browser: session.ready
  User->>Browser: Speak
  Browser->>Gateway: Audio candidate transport
  Gateway->>AI: Isolated STT input
  AI-->>Gateway: Transcript + response events
  Gateway-->>Browser: transcript.final / assistant.response
  AI->>Unreal: Speech + lip sync / gestures
  Unreal-->>Browser: Private WebRTC video/audio
  User->>Browser: Interrupt
  Browser->>Gateway: session.interrupt
  Gateway->>AI: Cancel turn and playback
  Gateway-->>Browser: session.interrupted
```

## 7. Browser audio transport benchmark — mandatory gate

| Criterion | WebSocket binary PCM | WebRTC audio |
|---|---|---|
| End-to-end latency | Measure | Measure |
| Packet loss/jitter recovery | Implement/test | Test native behavior |
| Echo cancellation and feedback | Browser capture pipeline tests | Browser capture pipeline tests |
| CPU/GPU utilization | Measure alongside Unreal + Whisper | Measure alongside Unreal + Whisper |
| Interruption latency | Measure | Measure |
| Multi-user isolation | Verify | Verify |
| Reconnect and NAT behavior | Verify | Verify |
| Audio/video synchronization | Verify | Verify |

Record hardware, network conditions, sample rate, frame size, p50/p95 latency, dropouts, interruption response and concurrency. **Do not finalize audio transport or assert performance until tested.** Avoid double capture, double TTS playback and echo loops. Preserve Nancy's medical safety and emergency routing.

## 8. Authorization matrix

| Resource/action | Anonymous | Authenticated owner | Other user |
|---|---|---|---|
| Register / begin OAuth | Allowed with rate limits | Allowed as appropriate | N/A |
| Read own profile/preferences | Denied | Allowed | Denied |
| List/read saved conversations | Denied | Allowed | Denied |
| Save/rename/delete/resume conversation | Denied | Allowed with CSRF + version controls | Denied (non-disclosing 404 preferred) |
| Start live session | Denied | Allowed subject to capacity and limits | Denied |
| Read/control live session | Denied | Allowed | Denied |
| Obtain WebRTC stream credentials | Denied | Allowed only for allocated worker | Denied |
| Internal Nancy bridge / database | Denied | Never directly exposed | Denied |

All ownership checks are server-side, including WebSocket handshake and every command; use least-privilege DB credentials and optionally PostgreSQL RLS as defense in depth. Never reuse an active Unreal audiovisual worker across users without full reset and isolation verification.

## 9. Errors, resilience and rate limits

| HTTP | Code | Meaning / client behavior |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Invalid request; show field guidance |
| 401 | `AUTH_REQUIRED` | Sign in again |
| 403 | `CSRF_INVALID` / `ACCOUNT_UNVERIFIED` | Reject action; guide user appropriately |
| 404 | `RESOURCE_NOT_FOUND` | Missing or not owned; do not reveal ownership |
| 409 | `SESSION_STATE_CONFLICT` | Invalid lifecycle transition |
| 409 | `CONVERSATION_VERSION_CONFLICT` | Reload before saving changes |
| 410 | `SESSION_EXPIRED` | Start new session; discard ephemeral context |
| 413 | `PAYLOAD_TOO_LARGE` | Reject oversized input |
| 422 | `INVALID_INPUT` | Pydantic validation failure, sanitized |
| 429 | `RATE_LIMITED` | Retry after `Retry-After` |
| 503 | `AVATAR_CAPACITY_UNAVAILABLE` | Offer voice-only fallback |
| 503 | `AI_BACKEND_UNAVAILABLE` | Show safe retry, preserve no false completion |
| 504 | `AI_BACKEND_TIMEOUT` | Time out request; allow recovery |

Rate-limit registration, login, recovery, session creation, concurrent sessions and audio throughput by IP/account/session; exact thresholds must be load-tested. Handle disconnects by revoking stream access, cancelling or expiring idle resources, and releasing workers. If a conversation is deleted during a resumed session, invalidate its restored context and prevent it from being re-saved without an explicit new conversation.

## 10. Contract examples

### Start a live video session

```http
POST /api/v1/sessions HTTP/1.1
Content-Type: application/json
Idempotency-Key: example-unique-request-id
X-CSRF-Token: <csrf-token>

{"mode":"video","avatar_id":"nancy"}
```

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "mode": "video",
  "status": "ready",
  "events_url": "/api/v1/sessions/550e8400-e29b-41d4-a716-446655440000/events",
  "stream": {"available": true, "credentials_endpoint": "/api/v1/sessions/550e8400-e29b-41d4-a716-446655440000/stream"}
}
```

### Explicitly save an active session

```http
POST /api/v1/conversations HTTP/1.1
Content-Type: application/json
Idempotency-Key: example-save-request-id
X-CSRF-Token: <csrf-token>

{"avatar_session_id":"550e8400-e29b-41d4-a716-446655440000","title":"My Nancy conversation"}
```

```json
{
  "id": "c0d2a94e-f6b3-4c1a-9e8d-52d4ac53a972",
  "version": 1,
  "saved_at": "2026-11-23T10:00:00Z"
}
```

## 11. Documentation and source layout

```text
AI-Avatar/
├── docs/
│   ├── PRD_UI.md
│   ├── System_Design_UI.md
│   ├── Database_Design_UI.md
│   └── API_Design_UI.md
├── tools/bridge/                   # Existing Nancy AI; protect interfaces
├── unreal/                        # Existing MetaHuman runtime
└── web/
    ├── frontend/
    └── backend/
        ├── app/main.py
        ├── app/api/v1/{auth,users,conversations,sessions}.py
        ├── app/services/{identity,conversation,orchestrator}.py
        ├── app/adapters/nancy_bridge.py
        ├── app/realtime/{events,audio}.py
        ├── app/security/
        ├── app/db/
        ├── openapi.yaml             # Generated/exported OpenAPI 3.1
        ├── asyncapi.yaml            # Versioned AsyncAPI event contract
        └── tests/{contract,security,integration}/
```

FastAPI's `/openapi.json` and interactive documentation should be available in development, with public production exposure controlled. Validate the generated OpenAPI 3.1 and AsyncAPI schemas in CI; produce typed frontend clients from reviewed contracts. Avoid undocumented endpoint drift.

## 12. Acceptance and implementation gates

1. Audit the actual Python/Unreal interfaces, their global state, capture/playback ownership, and UE Pixel Streaming support **before implementation**.
2. Tests: registration, verification, Google/Microsoft callback state/nonce/PKCE, session fixation/revocation, CSRF, rate limits and account-linking safety.
3. Tests: user A cannot read, resume, save, delete, interrupt or stream user B's session or conversation, including guessed UUIDs and WS reconnects.
4. Tests: explicit Save only, resume bounded context, repeat Save with optimistic version, idempotency, deletion and backup-restore reconciliation.
5. Tests: multiple concurrent voice sessions have independent prompts, transcripts, audio and TTS state; no cross-user leakage.
6. Benchmarks: WebSocket PCM vs WebRTC browser audio, video GPU capacity on RTX 3050, and voice-only fallback behavior.
7. Tests: error contracts, reconnect/backpressure, interruption, emergency safety, idle expiry, cancellation and worker cleanup.
8. Preserve existing Nancy functionality and test-first discipline; update project status/design docs; no push without owner approval.

**Not yet finalized:** measured audio transport choice, actual concurrent GPU/video capacity, precise timeouts/quotas, OIDC redirect configuration, unsaved session TTL, and production domain/TLS setup. These are explicit validation/configuration gates, not implied existing capabilities.

## 13. Endpoints added during implementation (UAV-011..027)

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/api/v1/live/config` | Public | `{ws_base, video_enabled, daily_minutes}` - where the browser opens voice WebSockets (empty = same origin) |
| GET | `/api/v1/sessions/{id}/ws-ticket` | Owner | `{ticket, expires_in:60}` - single use; sent as the WebSocket's first message `{type:"auth", ticket}` (cross-site only) |
| POST | `/api/v1/sessions/{id}/frame` | Owner + CSRF | JPEG <= 400 kB (read in pieces), <= 1 per 0.8 s -> 202 `{status, faces}`; 413 too large; 503 `WORKER_UNAVAILABLE` |
| POST | `/api/v1/sessions/{id}/camera-off` | Owner + CSRF | 204; worker forgets the frame |
| GET | `/api/v1/sessions/{id}/stream` | Owner | single-use 60 s signalling ticket (video) |

`GET /api/v1/sessions/{id}` also returns `conversation_id`, finalized `turns`, `warning` (e.g. video audio device
missing) and `audio: {rx_bytes, to_worker_bytes, mic_on}` (diagnostics: microphone bytes received from the browser
and forwarded to the Nancy worker). Extra WebSocket events: `transcript.processing`, `session.notice`.
`web/backend/openapi.json` is generated from the app and checked by `tests/test_openapi_file.py`.
