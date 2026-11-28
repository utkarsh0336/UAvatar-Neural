# UAvatar-Neural — AI Nancy with a neural (OpenTalking / QuickTalk) avatar

Real-time conversational AI Nancy for the UAvatar website: live video calls and voice chat where the avatar is rendered
by **OpenTalking + QuickTalk** on a local GPU (RTX 3050 8 GB) instead of Unreal/MetaHuman. Nancy's existing intelligence
(safety rules, RAG over the SPM Medicare knowledge base, live web lookup, Groq → Ollama fallback), speech recognition
(faster-whisper, CPU) and voices (ElevenLabs → Kokoro → Piper) are reused unchanged.

## Layout

| Path | What |
|---|---|
| `uavatar/web/` | Website: React + TypeScript frontend, FastAPI backend (PostgreSQL). `UAVATAR_VIDEO_ENGINE=metahuman\|neural` |
| `uavatar/tools/bridge/` | Nancy's brain/voice/listening bridge (per-session web workers) |
| `uavatar/docs_web/` | UI designs (screenshots) and UI documentation |
| `nancy_gateway/` | OpenAI-compatible LLM/STT/TTS gateway exposing Nancy's services to OpenTalking (127.0.0.1:8790) |
| `scripts/` | Setup / start / stop scripts (Windows + WSL2) |
| `docs_neural/` | PRD/design/benchmarks/licences/checklist for the neural avatar |
| `tests_neural/` | Gateway unit tests and WebRTC end-to-end test |
| `evidence/` | Measured benchmark outputs and screenshots |

OpenTalking itself is **not** vendored: clone `https://github.com/datascale-ai/opentalking` at commit
`8c739a5a6f114daf71aeace832a668c3ad60f536` (see `scripts/wsl_setup.sh`).

## Run (Windows 11 + WSL2 Ubuntu 22.04)

1. WSL setup (once): `wsl -d Ubuntu-22.04 -- bash scripts/wsl_setup.sh` (copy `scripts/wslconfig.example` to `%USERPROFILE%\.wslconfig` first).
2. `scripts\start_gateway.ps1`
3. `wsl -d Ubuntu-22.04 -- bash /mnt/c/.../scripts/wsl_start_quicktalk.sh`
4. `scripts\start_website_neural.ps1` → http://127.0.0.1:5173
5. Stop: `scripts\stop_all.ps1` and `scripts/wsl_stop_quicktalk.sh`.

Secrets are read from local env files (`C:\NancyData\uavatar\*.env`, `secrets\gateway.env`) and are never committed.
Browser e2e scripts need `E2E_PASSWORD` set for the local demo account.

## Not in this repository (by design)

The SPM Medicare knowledge base and its RAG index, model weights (QuickTalk, HuBERT, InsightFace, Kokoro, Piper,
faster-whisper, embeddings), secrets, logs and local environments.

## Licensing — evaluation only

QuickTalk weights (licence not stated) and InsightFace `buffalo_l` (non-commercial) block commercial use of the neural
engine until resolved; Piper lessac/priyamvada voices are non-commercial. See `docs_neural/Model_Licenses.md`.
