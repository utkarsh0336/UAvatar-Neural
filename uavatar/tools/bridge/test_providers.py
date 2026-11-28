"""UAV-036: Groq -> local Ollama and ElevenLabs -> local Kokoro fallbacks, each on its own, with no network.
Run: python test_providers.py"""
import io
import os
import time
import urllib.error

import nancy_bridge as nb
import voice

FAILS = []


def check(name, ok, got=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  (got {got})" if not ok else ""))
    if not ok:
        FAILS.append(name)


# ---------------------------------------------------------------- language model
calls = []


def groq_bad(p, m, c):
    calls.append("groq")
    raise RuntimeError("HTTP 401 invalid api key")
    yield  # noqa


def groq_ok(p, m, c):
    calls.append("groq")
    yield "Hello "
    yield "there."


def groq_midway(p, m, c):
    calls.append("groq")
    yield "Hel"
    raise RuntimeError("connection reset")


def ollama(p, m, c):
    calls.append("ollama")
    yield "Local answer."


nb.STATE["config"] = {"providers": {"groq": {"type": "g", "fallback": "ollama"}, "ollama": {"type": "o"}}}
groq = nb.STATE["config"]["providers"]["groq"]
nb.ADAPTERS["o"] = ollama

nb.ADAPTERS["g"] = groq_bad
out = "".join(nb.stream_llm(groq, [], None))
check("invalid Groq key: Ollama answers the same question, said once", out == "Local answer." and calls == ["groq", "ollama"], (out, calls))
check("key/credit error pauses Groq ~5 min", 290 < nb.LLM_STATE["down_until"] - time.time() <= 300)
calls.clear()
nb.ADAPTERS["g"] = groq_ok
out = "".join(nb.stream_llm(groq, [], None))
check("while paused Groq is not called at all", calls == ["ollama"], calls)
nb.LLM_STATE["down_until"] = 0
calls.clear()
out = "".join(nb.stream_llm(groq, [], None))
check("after the pause Groq is used again by itself (auto-restore, streamed)", out == "Hello there." and calls == ["groq"], (out, calls))
calls.clear()
nb.ADAPTERS["g"] = groq_midway
got, err = [], None
try:
    for ch in nb.stream_llm(groq, [], None):
        got.append(ch)
except RuntimeError as e:
    err = e
check("failure after first words: no second answer mixed in", err and got == ["Hel"] and calls == ["groq"], (got, calls))
check("a mid-answer failure does not pause Groq", nb.LLM_STATE["down_until"] == 0)

# ---------------------------------------------------------------- voice
os.environ.pop("ELEVENLABS_API_KEY", None)          # a real shared key in the shell must not leak into the test
os.environ.update(T_KEY_A="x", T_VID_A="va", T_KEY_B="y", T_VID_B="vb")
cfg = {"type": "elevenlabs", "selected": "jade", "fallback": {"type": "kokoro", "voice": "af_heart"},
       "voices": {"anika": {"key_env": "T_KEY_A", "voice_id_env": "T_VID_A", "kokoro_voice": "hf_alpha"},
                  "jade": {"key_env": "T_KEY_B", "voice_id_env": "T_VID_B", "kokoro_voice": "af_heart"}}}
local, sent = [], []


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_kokoro(c, text, pace):
    local.append(c["voice"])
    return 24000, b"\0\0" * 100


voice._synthesize_kokoro = fake_kokoro
mode = {"code": 200}


def fake_open(req, timeout=0):
    sent.append((req.full_url, req.headers.get("Xi-api-key")))
    if mode["code"] != 200:
        raise urllib.error.HTTPError(req.full_url, mode["code"], "x", {}, None)
    return Resp(b"\1\0" * 500)


import urllib.request  # noqa: E402
urllib.request.urlopen = fake_open

sr, pcm = voice.synthesize(cfg, "Hello Jade.")
check("Jade: her own key + voice id, 24 kHz audio", sr == 24000 and sent[-1] == ("https://api.elevenlabs.io/v1/text-to-speech/vb?output_format=pcm_24000", "y") and not local, sent)
cfg["selected"] = "anika"
voice.synthesize(cfg, "Hello Anika.")
check("switch to Anika: next sentence uses Anika's separate key + voice", sent[-1][0].split("/")[-1].startswith("va") and sent[-1][1] == "x", sent[-1])
mode["code"] = 402
res = voice.synthesize(cfg, "Out of credit.")
check("credits exhausted (402): Anika's local look-alike speaks (hf_alpha)", res and local == ["hf_alpha"], local)
check("402 pauses Anika 30 min", 1790 < voice.EL_STATE["down_until"]["anika"] - time.time() <= 1800)
n = len(sent)
voice.synthesize(cfg, "Still paused.")
check("while paused ElevenLabs is not called again", len(sent) == n and local[-1] == "hf_alpha")
cfg["selected"] = "jade"
mode["code"] = 200
voice.synthesize(cfg, "Jade unaffected.")
check("voices are independent: Jade still uses ElevenLabs", len(sent) == n + 1)
voice.EL_STATE["down_until"]["anika"] = 0
cfg["selected"] = "anika"
voice.synthesize(cfg, "Back again.")
check("after the pause Anika returns to ElevenLabs (auto-restore)", len(sent) == n + 2)
os.environ["T_KEY_B"] = ""
cfg["selected"] = "jade"
voice.synthesize(cfg, "No key.")
check("missing key: local voice (af_heart), no request sent", local[-1] == "af_heart" and len(sent) == n + 2)

os.environ.update(ELEVENLABS_API_KEY="shared", T_KEY_A="")
voice.EL_STATE["down_until"].clear()
cfg["selected"] = "anika"
voice.synthesize(cfg, "Shared key.")
check("one shared key: used when the voice has no key of its own", sent[-1][1] == "shared", sent[-1])
os.environ["T_KEY_A"] = "own"
voice.synthesize(cfg, "Own key.")
check("a voice's own key overrides the shared key", sent[-1][1] == "own", sent[-1])

import numpy as np  # noqa: E402
hot = (np.clip(np.sin(np.arange(24000) / 24000 * 2 * np.pi * 220) * 1.3, -1, 1) * 32767).astype(np.int16).tobytes()
y = np.frombuffer(voice._even_level(hot, 24000), np.int16).astype(np.float32) / 32768
check("hot ElevenLabs audio brought to Kokoro level with headroom (UAV-040)",
      abs(float(np.sqrt(np.mean(y * y))) - 0.09) < 0.01 and np.abs(y).max() <= 0.8, (np.sqrt(np.mean(y * y)), np.abs(y).max()))
check("sentence starts/ends faded (no click at joins)", abs(y[0]) < 1e-3 and abs(y[-1]) < 1e-3, (y[0], y[-1]))

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
