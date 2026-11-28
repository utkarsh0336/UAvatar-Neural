"""Manual end-to-end check (needs PostgreSQL, Ollama, a free worker slot): python -m tests.e2e_voice <wav> <email> <pw>
Logs in, starts a real voice session (real Nancy bridge worker), streams the WAV as microphone audio over the
WebSocket in real time, and prints the event flow with timings. Prints no transcript text unless --show."""
import sys
import time
import wave

import numpy as np
from fastapi.testclient import TestClient

from app.main import create_app

wav, email, pw = sys.argv[1:4]
show = "--show" in sys.argv
O = {"Origin": "http://127.0.0.1:5173"}
with TestClient(create_app(), base_url="http://127.0.0.1:5173") as c:
    assert c.post("/api/v1/auth/login", json={"email": email, "password": pw}, headers=O).status_code == 200
    H = {**O, "X-CSRF-Token": c.cookies.get("uavatar_csrf")}
    r = c.post("/api/v1/sessions", json={"mode": "voice"}, headers=H)
    print("create", r.status_code, r.json().get("status"))
    sid = r.json()["id"]
    t0 = time.time()
    while c.get(f"/api/v1/sessions/{sid}").json()["status"] == "starting":
        time.sleep(0.5)
    print(f"worker ready after {time.time() - t0:.1f}s:", c.get(f"/api/v1/sessions/{sid}").json()["status"])
    with wave.open(wav) as w:
        sr, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16)
    if sr != 16000:
        x = np.interp(np.arange(0, len(x) / sr, 1 / 16000), np.arange(len(x)) / sr, x).astype(np.int16)
    x = np.concatenate([x, np.zeros(16000 * 3, np.int16)])
    with c.websocket_connect(f"/api/v1/sessions/{sid}/events", headers={**O, "Cookie": "uavatar_session=" + c.cookies.get("uavatar_session")}) as ws:
        import threading
        seen, start = [], time.time()

        def reader():
            while True:
                try:
                    e = ws.receive_json()
                except Exception:  # noqa: BLE001
                    return
                seen.append(e)
                p = e["payload"]
                extra = (p.get("text", "")[:80] if show else f"{len(p.get('text', ''))} chars") if "text" in p else ""
                print(f"{time.time() - start:6.2f}s {e['type']} {extra}")

        threading.Thread(target=reader, daemon=True).start()
        time.sleep(1.5)                                     # mic switched on after session.ready
        step = 1600                                         # 100 ms chunks, real time
        for i in range(0, len(x), step):
            ws.send_bytes(x[i:i + step].tobytes())
            time.sleep(0.1)
        deadline = time.time() + 60
        while time.time() < deadline and not any(e["type"] == "assistant.finished" for e in seen):
            ws.send_bytes(np.zeros(step, np.int16).tobytes())
            time.sleep(0.1)
        types = [e["type"] for e in seen]
        print("RESULT heard:", types.count("transcript.final"), "audio chunks:", types.count("assistant.speaking"),
              "finished:", "assistant.finished" in types)
    if "--save-resume" in sys.argv:
        r = c.post("/api/v1/conversations", json={"avatar_session_id": sid}, headers=H)
        print("save", r.status_code)
        cid = r.json()["id"]
        c.post(f"/api/v1/sessions/{sid}/end", headers=H)
        r = c.post(f"/api/v1/conversations/{cid}/resume", json={"mode": "voice"}, headers=H)
        rsid = r.json()["id"]
        while c.get(f"/api/v1/sessions/{rsid}").json()["status"] == "starting":
            time.sleep(0.5)
        st = c.get(f"/api/v1/sessions/{rsid}").json()
        print("RESUME status", st["status"], "restored turns", r.json()["restored_turns"], "linked", st["conversation_id"] == cid)
        c.post(f"/api/v1/sessions/{rsid}/end", headers=H)
        print("delete", c.delete(f"/api/v1/conversations/{cid}", headers=H).status_code)
    else:
        c.post(f"/api/v1/sessions/{sid}/end", headers=H)
