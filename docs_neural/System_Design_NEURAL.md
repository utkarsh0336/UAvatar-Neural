# System Design — Neural Nancy (UAvatar-Neural)

Upstream: OpenTalking `8c739a5a` (Apache-2.0). Nancy services: AI-Avatar `tools/bridge` (unmodified), AI-Avatar `web/` (website).

## 1. Two integration paths (both use Nancy's real intelligence)

| Path | Used for | Brain / STT / TTS | Renderer | Status |
|---|---|---|---|---|
| **A. Gateway** | OpenTalking WebUI validation, benchmarks | `nancy_gateway/gateway.py` exposes bridge + faster-whisper + voice chain as OpenAI-compatible LLM/STT/TTS (127.0.0.1:8790) | OpenTalking pipeline (LLM→TTS→avatar) | Working with mock (tests_neural/e2e_webrtc.py) |
| **B. Renderer-only** (production website) | UAvatar website video calls | Existing per-session bridge web-worker exactly as voice mode today: browser mic → `/audio_in` (VAD, AEC, faster-whisper CPU, barge-in judge) → brain → TTS sentences | OpenTalking session (`model=quicktalk`), driven by `POST /sessions/{id}/speak_flashtalk_audio` with the bridge's **exact** TTS PCM (16 kHz) | Designed; needs QuickTalk (WSL2) to test — mock is rejected by that endpoint |

Why B for production: one STT pipeline per session, the existing turn-taking/AEC/barge-in/conversation-saving code is reused unchanged, and the
**same PCM** produces both Nancy's audible voice and her mouth movement (OpenTalking plays it over WebRTC with the generated frames, shared timestamps).

## 2. Path B data flow (video call, engine = neural)
```
Browser mic ──WS /api/v1/sessions/{id}/events──► AI-Avatar backend ──► bridge worker /audio_in (STT, VAD, AEC)
                                                                          │ reply text + TTS sentence PCM
Browser ◄──WebRTC (audio+video)── OpenTalking (QuickTalk, GPU) ◄─speak_flashtalk_audio (per sentence, 16 kHz)
Browser ◄──captions/state (existing WS events)── AI-Avatar backend
Barge-in: bridge cancels job ──► backend POST OpenTalking /sessions/{id}/interrupt (queued audio+frames dropped)
```
- Browser must NOT also play bridge PCM in neural mode (no duplicate playback); Nancy's audio arrives only via WebRTC.
- Browser AEC (`echoCancellation: true`) cancels the WebRTC playback in the same page; the bridge's echo guard stays on.
- OpenTalking stays on 127.0.0.1; WebRTC signalling (`/webrtc/offer`) is proxied by the AI-Avatar backend after its session-ownership check.

## 3. Rendering-engine selection (AI-Avatar website)
`UAVATAR_VIDEO_ENGINE = metahuman | neural` (default `metahuman`, unchanged behaviour). `neural` replaces only the video pool
(UnrealEditor + Pixel Streaming) with an OpenTalking session; voice mode is identical in both. Unreal and QuickTalk are never started together.

## 4. GPU admission (RTX 3050 8 GB)
One neural session at a time (OpenTalking unified = single worker). If the slot is busy or VRAM is short, `POST /sessions {mode:'video'}`
returns "voice-only offered". Voice mode never starts the renderer.

## 5. Interrupt context
OpenTalking records the full LLM text, not what was played. Path B: the bridge already tracks spoken audio (`mark_said`). Path A:
caller sends `POST /v1/nancy/interrupted {said}` to the gateway.

## 6. Ports (localhost only)
gateway 8790 · OpenTalking API 8210 · OpenTalking WebUI 5280 · AI-Avatar API 8000 / Vite 5173 · bridge workers: ephemeral.
