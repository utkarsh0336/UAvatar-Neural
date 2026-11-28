"""UAV-017: what Nancy sees in a website session (--web-worker only). The browser sends a small JPEG every few seconds
while the camera is on. Kept in memory only (never written to disk or logs); replaced by the next frame; forgotten
when stale. Presence = YuNet face count (CPU, ~4 ms). A question about what she sees asks the local multimodal model
(gemma3:4b, already installed, CPU) to describe the latest frame - no new model, no GPU (Unreal keeps the card)."""
import base64
import json
import re
import threading
import time
import urllib.request

import numpy as np

import presence

STALE = 8.0                  # seconds: an older frame means the camera is off / not sending
_LOCK = threading.Lock()
_STATE = {"jpeg": None, "faces": 0, "at": 0.0}
_DET = {}
MAX_W, MAX_H = 1280, 720


def jpeg_size(b: bytes) -> tuple[int, int]:
    """(width, height) from the JPEG SOF header - nothing is decoded, so huge declared sizes cost no memory."""
    if b[:2] != b"\xff\xd8":
        raise ValueError("not a jpeg")
    i = 2
    while i + 9 < len(b):
        if b[i] != 0xFF:
            raise ValueError("bad jpeg")
        m = b[i + 1]
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        n = int.from_bytes(b[i + 2:i + 4], "big")
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
        i += 2 + n
    raise ValueError("no jpeg size")
VISUAL = re.compile(r"\b(see|seeing|look|looking|looks|watch|camera|wearing|wear|holding|hold|show|showing|"
                    r"background|behind me|in my hand|my (shirt|face|hair|glasses|room)|what colou?r|how do i look|"
                    r"who am i|how many people|can you see)\b|dekh|dikh|पहन|देख|दिख", re.I)


def faces_in(jpeg: bytes) -> int:
    import cv2
    w, h = jpeg_size(jpeg)
    if not (0 < w <= MAX_W and 0 < h <= MAX_H) and not (0 < w <= MAX_H and 0 < h <= MAX_W):
        raise ValueError("image too large")
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not an image")
    h, w = img.shape[:2]
    with _LOCK:                                  # one shared detector: resize + detect never interleave
        d = _DET.get("det")
        if d is None:
            d = _DET["det"] = cv2.FaceDetectorYN.create(presence.MODEL, "", (w, h), 0.7)
        d.setInputSize((w, h))                   # one detector for every frame size
        _, f = d.detect(img)
    return 0 if f is None else len(f)


_CFG = {"base_url": "", "model": "", "warm": False}


def configure(base_url: str, model: str) -> None:
    _CFG.update(base_url=base_url, model=model)


# One description at a time (UAV-024): a request given up after WAIT seconds keeps running inside Ollama, so new
# requests queued behind it and every later question timed out. Now a single background look runs; a question waits
# up to WAIT for it, and a fresh enough result is reused.
# Looks are GENERAL (not written for one question) and timed by when their frame was taken, so a later question
# about something else, or after the scene changed, is never answered from an old, narrow description.
WAIT, FRESH = 9.0, 15.0          # a description older than 15 s (by its frame time) is not "what you see now"
GENERAL = "Describe the person and the scene"
_DESC = {"text": "", "at": 0.0, "busy": False, "done": None, "started": 0.0}


def _look(jpeg: bytes, question: str, describe_fn, frame_at: float = 0.0) -> threading.Event:
    with _LOCK:
        if _DESC["busy"]:
            return _DESC["done"]
        ev = threading.Event()
        frame_at = frame_at or time.time()
        _DESC.update(busy=True, done=ev, started=frame_at)

    def run():
        try:
            text = describe_fn(jpeg, GENERAL, _CFG["base_url"], _CFG["model"], 60)
            if text:
                with _LOCK:
                    _DESC.update(text=text, at=frame_at)
        except Exception:  # noqa: BLE001
            pass
        finally:
            with _LOCK:
                _DESC["busy"] = False
            ev.set()
    threading.Thread(target=run, daemon=True).start()
    return ev


def seen_now(jpeg: bytes, question: str, describe_fn=None) -> str:
    """A general description of a frame at most FRESH seconds old. A look that started before the question is
    allowed to finish, then a new look of the newest frame starts (all within WAIT)."""
    fn, asked, deadline = describe_fn or describe, time.time(), time.time() + WAIT
    while time.time() < deadline:
        with _LOCK:
            if _DESC["text"] and asked - _DESC["at"] < FRESH and _DESC["at"] >= asked - FRESH:
                return _DESC["text"]
            busy, latest, at = _DESC["busy"], _STATE["jpeg"] or jpeg, _STATE["at"] or asked
        ev = _DESC["done"] if busy else _look(latest, question, fn, at)
        ev.wait(max(0.0, deadline - time.time()))
        with _LOCK:
            if _DESC["text"] and asked - _DESC["at"] < FRESH:
                return _DESC["text"]
    return ""


def _warm_up(jpeg: bytes) -> None:
    """The first look after a start loads the vision part (~12-17 s on the CPU): start it when the camera turns on,
    not when the person asks; its description is also kept for a first question."""
    _look(jpeg, GENERAL, describe)


def accept_frame(jpeg: bytes) -> int:
    n = faces_in(jpeg)
    with _LOCK:
        _STATE.update(jpeg=jpeg, faces=n, at=time.time())
        start = _CFG["base_url"] and not _CFG["warm"]
        if start:
            _CFG["warm"] = True
    if start:
        _warm_up(jpeg)
    return n


def camera_off() -> None:
    with _LOCK:
        _STATE.update(jpeg=None, faces=0, at=0.0)
        _DESC.update(text="", at=0.0)


def fresh():
    with _LOCK:
        return dict(_STATE) if _STATE["jpeg"] and time.time() - _STATE["at"] < STALE else None


def describe(jpeg: bytes, question: str, base_url: str, model: str, timeout: float = 9.0) -> str:   # question unused: looks are general
    prompt = ("Describe the person in this image: their clothing and its colours, what they are holding, and the "
              "background. Do not mention ethnicity, nationality, age or who they might be.")
    body = {"model": model, "prompt": prompt, "images": [base64.b64encode(jpeg).decode()], "stream": False,
            "options": {"temperature": 0, "num_predict": 70, "repeat_penalty": 1.4, "num_gpu": 0}}   # CPU: GPU is Unreal's
    req = urllib.request.Request(base_url.rstrip("/") + "/api/generate", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return tidy(json.loads(r.read()).get("response") or "")


def tidy(text: str) -> str:
    """Small vision models sometimes loop ("wall, wall, wall"): drop immediate repeats, keep 3 sentences at most."""
    words, out = text.split(), []
    for w in words:
        if len(out) >= 2 and w.strip(",.").lower() in {x.strip(",.").lower() for x in out[-2:]}:
            continue
        out.append(w)
    sent = re.split(r"(?<=[.!?])\s+", " ".join(out).strip())
    return " ".join(sent[:3])


def note(user_text: str, base_url: str, model: str, describe_fn=describe) -> str:
    """Per-message context for the LLM (never shown or spoken as such)."""
    f = fresh()
    visual = bool(VISUAL.search(user_text or ""))
    if not f:
        return ("(Camera: off - you cannot see the person; if they ask what you see, say your camera view is off.)\n"
                if visual else "")
    who = "nobody is in view" if f["faces"] == 0 else ("one person is in front of the camera" if f["faces"] == 1
                                                         else f"{f['faces']} people are in view")
    base = ("(You DO have a live camera view of the person right now through their webcam - you are not text-only. "
            "Never describe your own actions, looks or gestures in words - just talk. "
            f"Camera: {who}.")
    if not visual:
        return base + ")\n"
    if base_url or model:
        _CFG.update(base_url=base_url or _CFG["base_url"], model=model or _CFG["model"])
    seen = seen_now(f["jpeg"], user_text, describe_fn)
    if seen:
        return base + f" What you see (a few seconds ago): {seen} Answer from this as what you see; if it does not " \
                      "show what they ask about, say you can't make that out.)\n"
    return base + " You could not make out the details this moment - say you can see them but ask them to hold " \
                  "still or ask again in a moment.)\n"
