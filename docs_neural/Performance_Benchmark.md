# Performance Benchmark — RTX 3050 8 GB · Ryzen 9 5950X · 32 GB · Windows 11 + WSL2 Ubuntu 22.04

All numbers measured 2026-11-28; nothing estimated. Evidence under `evidence/`.

## 1. Official offline QuickTalk benchmark (`opentalking-quicktalk-bench`, cold)
Template: 5 s still video from `New-Nancy.jpg` (474×596). Audio: Nancy's real TTS clip (3.69 s, contains P/B/M).

| Metric | Value |
|---|---|
| init (incl. 18.1 s face detection, cached afterwards) | 21.6 s |
| first frame | 2.0 s |
| render | 20.6 FPS (cold, single run) |
| peak VRAM (whole GPU, baseline 0.98 GB) | 2.76 GB |
| output | 474×596, 25 fps, 92 frames — `evidence/quicktalk/nancy_still_5s_tts_jade.mp4` |

## 2. Live end-to-end (`tests_neural/e2e_webrtc.py`, real aiortc WebRTC client, avatar `nurse-nancy`)
Pipeline: OpenTalking (WSL, QuickTalk CUDA) ← Nancy gateway (Windows: bridge brain, Kokoro CPU TTS) → WebRTC → client.
"First audio" = from sending the user's text to the first audible WebRTC audio (includes LLM + TTS + QuickTalk + WebRTC; excludes STT).

| Setting | Turn 1 (short) | Turn 2 (long answer) | First QuickTalk chunk | Generate time / audio | Interrupt → silence |
|---|---|---|---|---|---|
| Mock renderer (no GPU) | 0.37–0.95 s | 1.67–2.4 s | — | — | 6–151 ms |
| QuickTalk default, cold | 5.29 s | 3.70 s | 4.21 s | 9.15 s / ~10 s | 19 ms |
| QuickTalk default, warm | 3.07 s | 4.02 s | 1.07 s | — | 16 ms |
| **QuickTalk tuned** (`SLICE_LEN=12`, `PREBUFFER=1`) run 1 | **0.84 s** | **2.56 s** | **0.67 s** | **7.94 s / ~10 s** (RTF 0.79) | **21 ms** |
| **QuickTalk tuned** run 2 | **0.84 s** | **2.24 s** | **0.67 s** | **7.65 s** | **19 ms** |

VRAM in use on the whole GPU during live sessions: **2.5–2.6 GB** (target < 6 GB). Video 474×596 @ 25 fps over WebRTC.

## 3. Targets
| Target | Result | Status |
|---|---|---|
| ~512 px output, aspect preserved | 474×596 (source photo size) | Met (limited by photo resolution) |
| 25 FPS | live 25 fps stream; generation RTF 0.79 (≈ 31 FPS capacity) tuned | Met (warm); cold offline bench 20.6 FPS |
| Peak GPU < 6 GB | 2.76 GB peak | Met |
| End-of-speech → first audible < 2 s | text→audio 0.84 s short / 2.2–2.6 s long; **+ STT 0.5–2.4 s not yet included** | Partly met — full mic-to-voice to be measured |
| Interruption < 250 ms | 16–21 ms (QuickTalk) | Met |
| A/V sync ≤ 80 ms | not yet measured | Pending |
| 30-minute session | not yet run | Pending |

## 4. Known limits
- ElevenLabs returns HTTP 401 → Kokoro CPU voice used for all numbers above.
- Still-photo template: QuickTalk animates the mouth only — no blinks or head motion (needs authorised Nancy reference video).
- Cold start: first session after server start pays ~4 s extra on the first chunk; prewarm (`POST /avatars/nurse-nancy/prewarm`) removes most of it.
