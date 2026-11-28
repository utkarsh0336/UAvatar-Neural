# Implementation Checklist â€” UAvatar-Neural

Upstream OpenTalking commit: `8c739a5a6f114daf71aeace832a668c3ad60f536` (2026-09-04)

| ID | Requirement | Status | Files | Test | Evidence | Blocker |
|---|---|---|---|---|---|---|
| P1-01 | Git | Done | - | Pass | git 2.56.0 | - |
| P1-02 | Python (host) | Done | - | Pass | 3.12.10 (QuickTalk uses 3.11 in WSL via uv) | - |
| P1-03 | uv | Done | - | Pass | uv 0.13.10 (user install) | - |
| P1-04 | Node/npm | Done | - | Pass | node 26.13.0 / npm 11.20.0 | - |
| P1-05 | FFmpeg (Windows) | Done | - | Pass | ffmpeg 9.1 full_build (gyan.dev) on PATH | - |
| P1-06 | NVIDIA driver | Done | - | Pass | RTX 3050 8 GB, driver 610.88 | - |
| P1-07 | WSL2 + Ubuntu 22.04 | Done | scripts/wslconfig.example (mirrored net) | Pass | Ubuntu 22.04.5, WSL2; SVM enabled in BIOS by user (Gigabyte X570S); RTX 3050 visible in WSL | - |
| P1-08 | PyTorch CUDA (WSL) | Done | scripts/wsl_setup.sh | Pass | torch 2.10.0+cu128 cuda=True RTX 3050 (logs/wsl_setup2.log) | - |
| P1-09 | Disk space | Done | - | Pass | C: 647 GB free | - |
| P1-10 | Ports | Done | - | Pass | 5432 (Postgres), 11434 (Ollama) in use; 8210/5173 free | - |
| P1-11 | Setup script | Done | scripts/wsl_setup.sh | Pass | resumable; fixed: `uv run` triggers upstream uv sync failure -> uses .venv/bin/python | - |
| P4-01 | Nancy reference | Copied | assets/nancy_ref/New-Nancy.jpg | - | 474x596 px (low res; user confirmed rights) | Higher-res photo/video recommended |
| P1-12 | Start/stop scripts (Windows) | Done | scripts/start_gateway.ps1, scripts/start_opentalking.ps1, scripts/stop_all.ps1 | Pass | all 3 services listen on 127.0.0.1 only (verified Get-NetTCPConnection) | - |
| P2-01 | OpenTalking install (native Win, mock) | Done | opentalking/.venv (py3.11) | Pass | `uv sync` fails upstream (no lockfile; onnxruntime-gpu has no cp310 wheel) -> used documented pip path: `uv pip install -e .[dev]` | Upstream packaging issue |
| P2-02 | Mock backend + API health | Done | scripts/start_opentalking.ps1 | Pass | evidence/mock/e2e_webrtc.json `api_health=true` | - |
| P2-03 | WebRTC audio+video | Done | tests_neural/e2e_webrtc.py (aiortc client) | Pass | 623 video frames, 12.66 s audio @48 kHz received | Mock frames only, NOT a neural avatar |
| P2-04 | LLM streaming via Nancy | Done | nancy_gateway/gateway.py | Pass | SSE from unmodified bridge web-worker; first text 0.14-2.0 s | - |
| P2-05 | TTS via Nancy voice chain | Done (fallback) | nancy_gateway/gateway.py | Pass | Kokoro CPU 16 kHz PCM; ElevenLabs returns **HTTP 401** -> auto local fallback worked | **User: renew ElevenLabs key/entitlement** |
| P2-06 | Subtitles | Done | - | Pass | `subtitle.chunk` events | - |
| P2-07 | Interruption | Done | tests_neural/e2e_webrtc.py | Pass | audio stopped 6-130 ms after /interrupt (3 runs); in-flight TTS cancelled (`tts cancelled by client`); WebRTC kept open | Pending caller: gateway `POST /v1/nancy/interrupted {said}` added (bridge marks only heard words); website must call it with subtitles shown (OpenTalking stores full LLM text) |
| P2-08 | STT via Nancy faster-whisper | Done | nancy_gateway/gateway.py | Pass | small/CPU int8, 3.7 s clip in 2.4 s, exact transcript (evidence/gateway/smoke_results.json) | Browser mic path not yet tested |
| P2-09 | Latency text-in -> first audio | Improved | nancy_gateway/gateway.py (first-clause streamed TTS, voice warm-up) | Near target | before 3.3 s; after 0.95 s (turn 1), 1.67-2.2 s (long answers) incl. LLM ~1 s; target < 2 s | Excludes STT (~0.5-2.4 s CPU) - full mic-to-voice not yet measured |
| P6-01 | Nancy intelligence adapter | Done | nancy_gateway/gateway.py | Pass | intro "I am Nancy", SPM Medicare RAG answer, Groq->Ollama, safety untouched (bridge unmodified) | Hinglish question answered in English (existing LANG-001 policy: session language) |
| P2-10 | Captions free of Markdown | Done | nancy_gateway/gateway.py `plain_text` | Pass | tests_neural/test_gateway_unit.py (3 passed); e2e captions clean | - |
| P22-01 | License audit | Done | docs_neural/Model_Licenses.md | - | QuickTalk weights "other"/unstated; InsightFace buffalo_l non-commercial; Piper lessac/priyamvada non-commercial | **Commercial deployment blocked** |
| P22-02 | Commercial license gate | Done | scripts/start_opentalking.ps1 | Pass | `NANCY_DEPLOYMENT=commercial -Backend quicktalk` refused | - |
| P11-00 | Website integration design | Designed | docs_neural/System_Design_NEURAL.md | - | Path B: bridge TTS PCM -> OpenTalking `speak_flashtalk_audio` (exact same audio for voice + lips) | Needs QuickTalk (mock rejected by endpoint) |
| P3-01 | QuickTalk weights + assets | Done | ~/opentalking-workspace/models/quicktalk (1.7 GB, outside Git) | Pass | quicktalk.pth, repair.npy, chinese-hubert-large, auxiliary/models/buffalo_l | Licence: evaluation only |
| P3-02 | Official offline QuickTalk benchmark | Done | scripts/wsl_quicktalk_bench.sh | Pass | evidence/quicktalk/nancy_still_5s_tts_jade.{mp4,log,summary.json}: render 20.6 FPS, first frame 2.0 s (cold), init 21.6 s (18 s face detect, cached after), peak VRAM 2.76 GB | 25 FPS target not met (cold run) |
| P3-03 | Generated video verified | Done | evidence/quicktalk/contact_sheet.png | Pass (visual) | Nancy identity, eyes, hair, scrubs, stethoscope preserved; mouth varies with speech | Still-photo template: no blinks/head motion (needs Nancy reference video) |
| P3-04 | QuickTalk live server (WSL) | Done | scripts/wsl_start_quicktalk.sh, wsl_stop_quicktalk.sh, wsl_timing.sh | Pass | API+WebUI on 127.0.0.1 only (ss -ltn); LLM/STT/TTS = Nancy gateway | - |
| P3-05 | WSL<->Windows WebRTC | Done | scripts/wslconfig.example (`hostAddressLoopback=true`) | Pass | ICE failed before fix (all pairs); 776 frames received after | - |
| P3-06 | Full e2e benchmark (live neural) | Done | tests_neural/e2e_webrtc.py --model quicktalk --avatar nurse-nancy | Pass | docs_neural/Performance_Benchmark.md: first audio 0.84 s / 2.2-2.6 s, interrupt 19-21 ms, VRAM 2.6 GB | Long answers slightly above 2 s; STT not included |
| P4-02 | `nurse-nancy` avatar | Done | scripts/wsl_register_nancy.sh; OpenTalking POST /avatars/custom | Pass | stable id, quicktalk, prewarm ready (14 s), live frame evidence/quicktalk/received_frame.png | Photo-only: mouth animation only; needs reference video for blinks/head motion |
| P15-01 | QuickTalk latency tuning | Done | wsl_start_quicktalk.sh (SLICE_LEN=12, PREBUFFER=1) | Pass | first chunk 4.2 s -> 0.67 s; RTF 0.9 -> 0.79 | - |
| P11-01 | Rendering-engine selection | Done | AI-Avatar worktree branch `neural-video` @ dae9888: config.py `UAVATAR_VIDEO_ENGINE` | Pass | default metahuman (test_default_engine_is_metahuman); backend 42/42 | Not merged/pushed (owner decision) |
| P11-02 | Website neural video call (Path B) | Done | sessions.py, services/neural.py, VideoSession.tsx, lib/neuralVideo.ts | Pass | browser e2e (Edge): live 474x596 frames advancing, audio+video one WebRTC stream, Nancy audible 3.5 s RMS 0.31, 262 frames decoded / 5 dropped; evidence/website/neural_video_call.png | - |
| P11-03 | Same TTS audio drives voice + lips | Done | sessions.py `speak_chunk` -> `speak_flashtalk_audio` | Pass | test_tts_chunk_drives_renderer_and_is_not_played_twice | - |
| P11-04 | Interrupt (bridge + renderer) | Done | sessions.py `interrupt` | Pass (unit) | test_interrupt_cancels_bridge_and_renderer | Live barge-in latency in browser not yet measured |
| P11-05 | GPU admission + voice fallback + cleanup | Done | open_session / release_all | Pass | 2nd video call -> 503 fallback_available; slot freed on end (unit + e2e "second call starts") | - |
| P6-02 | RAG answer in website neural call | Done | - | Pass | full SPM Medicare answer from knowledge index (e2e) | - |
| P18-01 | Save conversation in neural call | Done | existing conversations API | Pass | e2e "saved" | 3 test conversations left in demo account |
| P14-00 | MetaHuman regression | Partial | - | Existing tests pass | default path code unchanged | Live Unreal run not executed (not run together with QuickTalk) |
| P11-06 | Standalone project copy | Done | uavatar/ (web, tools/bridge, docs_web from neural-video), knowledge_base/ (394 MB copy of AI-Avatar KB), uavatar/tools/bridge/.rag (46 MB index copy); embed/voice/ocr/speaker models = junctions to AI-Avatar | Pass | own venv: backend 43/43; own node_modules: vitest 35/35, build; gateway + website scripts use the copy | - |
| P11-07 | Video starts without waiting for mic | Done | VideoSession.tsx (neural branch) | Pass | root cause of owner's silent call: offer never sent while mic prompt pending; now video connects at once, voice unmuted after mic | - |
| P9-01 | Nancy greets on connect | Done | sessions.py `greet` + `session.greet`; config `neural_greeting` | Pass | silent-mic e2e: greeting shown + audible + lip-synced; test_neural_call_greets_once | Bridge RAG-008c strips "(Hello) I'm Nancy" for un-greeted messages -> greeting says "This is Nancy" |
| P11-08 | UI images = OpenTalking Nancy | Done | uavatar/web/frontend/public/nancy-portrait.jpg, nancy-poster.jpg (old kept as *.metahuman.jpg) | Pass (visual) | qa/captures/video_picker.png | - |
| P11-09 | Visual match to docs_web | Done | e2e/capture_screens.cjs; VoiceSetup, VoiceSession, Chrome (TopBar), Simple (Help), Profile | Pass | all mapped screens compared side by side (uavatar/docs_web/UI_VISUAL_QA.md); tsc, vitest 35/35, build, neural e2e all PASS | Sample-content areas intentionally left as Coming Soon / empty (no rights / no V1 data) |
