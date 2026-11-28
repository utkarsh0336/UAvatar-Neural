# Model & Dependency License Audit — UAvatar-Neural

Audit date: 2026-11-28 · OpenTalking commit `8c739a5a6f114daf71aeace832a668c3ad60f536` · Not legal advice.

**Deployment status: DEVELOPMENT / EVALUATION ONLY.** Commercial deployment is BLOCKED (see Blockers).
`scripts/start_opentalking.ps1` refuses neural backends when `NANCY_DEPLOYMENT=commercial`.

| # | Component | License | Commercial | Restriction / evidence | Source |
|---|---|---|---|---|---|
| 1 | OpenTalking framework code | Apache-2.0 | Yes | Keep LICENSE/NOTICE. Docs: weights "may have their own licenses" | opentalking/LICENSE; README.en.md:365-367 |
| 2 | QuickTalk weights (`quicktalk.pth`, `repair.npy`) | HF field "other", no license text | **Unclear → blocked** | Card: "review the upstream model cards and licenses before redistribution" | https://huggingface.co/datascale-ai/quicktalk |
| 3 | HuBERT (`chinese-hubert-large` dir; card says = facebook/hubert-large-ls960-ft) | Apache-2.0 (or MIT for TencentGameMate) | Yes | Attribution | HF model cards |
| 4 | InsightFace library code | MIT | Yes | — | github.com/deepinsight/insightface |
| 5 | **InsightFace `buffalo_l` pretrained pack** (used by QuickTalk face detector: `opentalking/models/quicktalk/runtime_v2.py:427-431`, `FaceAnalysis()` default) | Non-commercial research only | **No** | "pretrained models … are for non-commercial research only"; commercial: recognition-oss-pack@insightface.ai | InsightFace README / python-package |
| 6 | Kokoro-82M (Nancy local voice) | Apache-2.0 | Yes | Attribution | huggingface.co/hexgrad/Kokoro-82M |
| 7 | **Piper en_US-lessac-high** (Kokoro's fallback in AI-Avatar) | Repo MIT; training data Blizzard-2013 Lessac license | **No (high risk)** | "Research Purposes only", excludes commercial voice synthesis | piper-voices MODEL_CARD → CSTR license |
| 8 | **Piper hi_IN-priyamvada-medium** | Dataset CC BY-NC-SA 4.0 | **No** | NonCommercial + ShareAlike | piper-voices MODEL_CARD |
| 9 | faster-whisper small (Systran) | MIT | Yes | Attribution | huggingface.co/Systran/faster-whisper-small |
| 10 | ElevenLabs | Commercial API ToS | Per account plan | Key currently returns HTTP 401 | ElevenLabs account |
| 11 | Ditto (alternative) | Code Apache-2.0; weights card unclear; bundles InsightFace detectors | **Unclear / No** (inherits #5) | | github antgroup/ditto-talkinghead |
| 12 | SoulX-FlashHead (alternative) | Code Apache-2.0; Pro variant (Wan VAE) Apache-2.0 end-to-end; Lite uses LTX VAE (Open-RAIL-M) | Pro: Yes; Lite: use-restricted | "If you only use Pro variant … under Apache-2.0" | HF Soul-AILab/SoulX-FlashHead-1_3B |
| 13 | MuseTalk (alternative) | MIT; weights "available for any purpose, even commercially" | Yes (own weights); deps (whisper, sd-vae, dwpose, S3FD, face-parse) unverified | | github TMElyralab/MuseTalk |

## Blockers for commercial deployment
1. **InsightFace buffalo_l** (QuickTalk preprocessing). Unblock: InsightFace commercial license, or replace detector + 106-pt landmarks with a commercially licensed model (needs QuickTalk compatibility test).
2. **QuickTalk weights** license unstated. Unblock: written commercial terms from datascale-ai.
3. **Piper voices** (AI-Avatar fallback chain). Unblock: drop Piper from commercial config; Kokoro (Apache-2.0) covers en + hi (`af_heart`, `hf_alpha`).

## Implication for Phase 16
SoulX-FlashHead **Pro** is the only evaluated renderer reported as Apache-2.0 end-to-end; MuseTalk second (dependency audit pending). Both are candidates if QuickTalk licensing cannot be resolved — evaluated only after QuickTalk baseline, one model at a time, VRAM permitting (8 GB).

Unverified (to do): Ditto LICENSE file text; LivePortrait/S2G-MDDiffusion; MuseTalk dependency models.
