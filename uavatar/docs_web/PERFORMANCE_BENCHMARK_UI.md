# UAvatar V1 — Performance Benchmarks

## Video capacity probe (UAV-002, 2026-11-24) - RTX 3050 8 GB, driver 610.88, UE 5.8 editor `-game -RenderOffScreen`, 1280x720
Evidence (outside git): `C:/NancyData/uavatar/qa/` (screenshot + 3 Unreal logs).

| Case | Result |
|---|---|
| Desktop-style launch (no flags), live project | Runs; no streamer created; GPU memory 1.9 -> 5.4 GB (windowed 1280x720) |
| 1 streamed instance + Epic signalling (UE5.8 @ 818bc49) + headless Edge | Real Nancy visible in the browser; playing 3.6 s after page open; **49 fps** delivered (uncapped offscreen), 14 dropped of ~500; GPU 96 %; +3.35 GB GPU memory |
| 2 streamed instances (2nd capped `t.MaxFPS 30`) | GPU memory 7.9 / 8.0 GB, then `DXGI_ERROR_DEVICE_HUNG` - **both crashed** within ~1 min |

**Measured video capacity: 1 live Nancy at a time**, and not while the desktop app renders. Users beyond that get
voice-only. Video workers must cap at 30 fps (offscreen ignores the desktop's VSync lock) and hide the desktop's
in-game control panel (it appears in the stream). Not yet measured: audio transport, per-worker RAM, desktop fps
while a video worker runs (not allowed: same GPU), packaged-build streaming.

## Voice sessions (UAV-006, 2026-11-24) - live site, WS PCM16 16 kHz in / PCM chunks out, local network
`web/backend/tests/e2e_two_users.py`: two signed-in users at the same time, real workers, WAVs streamed in real time.

| Measure | Result |
|---|---|
| Isolation | 0 events from the other session in either stream; separate transcripts and audio |
| Final transcript -> first Nancy audio | A 2.0 s, B 2.24 s (both concurrent) |
| Worker start (cold, Whisper + voice loaded) | 12.6 s; with the warm worker 0.3 s |
| RAM per worker | 2.9-3.8 GB |
| GPU memory | 3.0 GB with 1 idle worker -> 5.3 GB peak with 3 workers (2 busy + 1 warm); each worker loads Whisper medium on the GPU (~1 GB) |

Consequence: 3 voice workers + 1 live video instance (+3.35 GB) would exceed 8 GB. Before UAV-008 either run voice
workers' Whisper on the CPU (small model) or cap voice workers at 1 while video is live. WebRTC audio was not
benchmarked (no WebRTC audio path exists yet; WS audio meets the latency above) - API-04 stays open.

Required before finalising (API_Design_UI §7): WS PCM vs WebRTC audio (p50/p95 latency,
interruption latency, jitter/dropouts, STT quality, CPU/GPU/RAM/VRAM, browser compatibility, concurrency);
video worker capacity and desktop frame rate on the RTX 3050; per-worker RAM/VRAM (CPU-small vs GPU-medium Whisper).

Known desktop baseline (RAG-002, 2026-11-21): packaged app 30.0 fps, GPU 28.2 ms/frame, 6.4 GB GPU memory;
bridge RAM 2.9 GB with bge-m3 + reranker (RAG-005d).
