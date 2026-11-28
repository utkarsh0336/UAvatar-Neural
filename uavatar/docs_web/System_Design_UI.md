# UAvatar — UI System Design

**Status:** Proposed architecture for local-first implementation  
**Scope:** Existing AI Nancy MetaHuman integrated into the UAvatar website. Avatar customization remains **Coming Soon**.

## 1. System architecture

```mermaid
flowchart TD
    U[Multiple browser users] --> FE[React + TypeScript UAvatar UI]
    FE --> AUTH[Web Backend: Authentication and Sessions]
    AUTH --> DB[(Local database: users and saved conversations)]
    FE <-->|WebSocket: audio, commands, transcripts| API[Session-aware Browser API Adapter]
    API --> ORCH[Session Orchestrator and Capacity Manager]
    ORCH --> AI[Existing Python Nancy Bridge]
    AI --> STT[faster-whisper]
    AI --> LLM[Ollama]
    AI --> TTS[Kokoro TTS]
    ORCH <-->|Session-routed control| UE[Unreal Engine + NancyBridge]
    AI <-->|Existing local HTTP/JSON interface| UE
    UE --> FACE[MetaHuman Nancy + Speech2Face]
    FACE --> PS[Pixel Streaming / WebRTC — pending validation]
    PS --> FE
```

**Notes:** Preserve the existing Python and Unreal pipeline. New adapters must isolate user sessions. Pixel Streaming compatibility and GPU capacity require benchmarking before commitment.

## 2. Authentication

```mermaid
flowchart TD
    A[Login / Register] --> B{Choose method}
    B --> C[Email and password: create account / sign in]
    B --> D[Continue with Google: OIDC]
    B --> E[Continue with Microsoft: OIDC]
    C --> F[Email verification / password recovery]
    D --> G[Validate provider identity]
    E --> G
    F --> H[Application session]
    G --> H
    H --> I[UAvatar Dashboard]
```

**Notes:** Social sign-in can create an account subject to registration policy. Account linking requires verified ownership. **Open decision:** public self-registration versus approved/invited users. Google/Microsoft login needs internet connectivity even for a local website.

## 3. Real-time conversation

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Web Session Adapter
    participant P as Python Nancy Bridge
    participant U as Unreal NancyBridge
    B->>W: Start authenticated conversation
    W->>P: Allocate isolated AI session
    B->>W: Microphone audio
    W->>P: Route audio to STT
    P-->>W: Recognized text / status
    W-->>B: Live transcript
    P->>P: Safety → LLM → Kokoro TTS
    P->>U: Speech audio and animation plan
    U->>U: Speech2Face + gestures
    U-->>B: Pixel Streaming video/audio
    P-->>W: Nancy reply and captions
    W-->>B: Transcript update
```

**Notes:** Only one microphone and playback path should own each session. The current bridge uses global/local-device assumptions; concurrent session isolation is a required engineering change, not an existing capability.

## 4. Concurrent-user capacity

```mermaid
flowchart TD
    S[Authenticated user sessions] --> O[Session Orchestrator]
    O --> A[Independent AI/voice session state]
    O --> V{Live avatar worker available?}
    V -->|Yes| R[Assign isolated Unreal streaming worker]
    V -->|No| Q[Queue / voice-only fallback / capacity notice]
    R --> X[Private video/audio stream for assigned user]
```

**Notes:** Multiple simultaneous conversations are a product requirement. Independent concurrent video avatars are **not yet validated** on the RTX 3050; no shared live stream should leak one user's conversation to another. The fallback/queue policy remains to be finalized.

## 5. Saved conversations

```mermaid
flowchart LR
    LIVE[Active private session] --> SAVE{User clicks Save?}
    SAVE -->|Yes| DB[(Saved transcript + metadata)]
    SAVE -->|No| DROP[Discard after session / recovery window]
    DB --> LIST[My Saved Conversations]
    LIST --> READ[View / rename / delete]
```

**Notes:** Saving is opt-in. Do not store raw audio or video by default. Define temporary session expiry and deletion rules before implementation.

## 6. Repository boundaries

```mermaid
flowchart TD
    ROOT[AI-Avatar repository] --> WEB[web/ — new UAvatar website]
    ROOT --> BRIDGE[tools/bridge/ — existing Python AI]
    ROOT --> UNREAL[unreal/Plugins/NancyBridge/ — existing Unreal integration]
    ROOT --> DOCS[docs/ — existing project documentation]
    WEB --> FRONT[frontend/ — React UI]
    WEB --> BACK[backend/ — auth, sessions, API, persistence]
```

**Notes:** Do not duplicate Nancy's STT, LLM, TTS, safety or lip-sync implementation. Keep `docs/System_Design.md` and `docs/Project_Status.md` aligned with approved changes.

## 7. UI feature scope

| Feature | Release status |
|---|---|
| Login, registration, Google/Microsoft sign-in | V1 — Planned |
| Nancy live video conversation | V1 — Planned |
| Voice conversation | V1 — Planned |
| Live transcription | V1 — Planned |
| Microphone controls | V1 — Planned |
| User-initiated saved conversations | V1 — Planned |
| Fullscreen avatar view | V1 — Planned |
| Six-step Avatar Builder | Coming Soon |
| Gender, skin and hair customization | Coming Soon |
| Animated / stylized 3D avatars | Coming Soon |
| Multiple avatar selection | Coming Soon |
| Outfit and appearance customization | Coming Soon |

## 8. Remaining design decisions / validation gates

| Item | Status |
|---|---|
| Public registration vs approved/invited accounts | Open |
| Pixel Streaming compatibility and measured RTX 3050 capacity | Validate |
| Concurrent AI sessions and isolated Unreal workers | Design and benchmark |
| Queue vs voice-only fallback when video workers are full | Open |
| Unsaved session expiry / recovery period | Open |
| Authentication redirect URLs, domains and provider registration | Configure |
| Browser audio transport, echo control and interruption handling | Validate |
| Local database choice and migration strategy | Finalize |

**Engineering gate:** Audit first, implement behind tested adapters, update existing design documentation, run regression tests and independent QA, and push only with owner approval.

## UAV-017 camera and status indicator
Browser camera -> `POST /sessions/{id}/frame` (owner + CSRF, <=1/0.8 s, <=400 kB JPEG 320x240) -> worker `/frame`
(memory only, replaced each frame, stale after 8 s; `/camera_off` clears). YuNet face count (CPU ~15 ms) adds a
presence note to every answer; questions about seeing/wearing/holding add a description from the installed
gemma3:4b (CPU, `num_gpu: 0` so Unreal keeps the GPU; ~2.6 s warm, ~17 s cold). Status events: VAD speech_start ->
`transcript.partial`, speech_end -> `transcript.processing`, chat -> `assistant.thinking`, text before audio ->
`assistant.response`, audio -> `assistant.speaking`; finished/interrupted/error clear it.
