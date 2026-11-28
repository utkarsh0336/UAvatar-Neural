"""Against the RUNNING site: stream a WAV as the mic in real time and print the event timeline relative to the start of
the audio, so interruption latency is visible. Usage: python -m tests.e2e_barge <wav> <email> <password> [stop_at_s]"""
import asyncio
import json
import sys
import time
import wave

import httpx
import numpy as np
import websockets

BASE, O = "http://127.0.0.1:5173", {"Origin": "http://127.0.0.1:5173"}


async def main(wav, email, pw, stop_at):
    async with httpx.AsyncClient(base_url=BASE, headers=O, timeout=30) as c:
        (await c.post("/api/v1/auth/login", json={"email": email, "password": pw})).raise_for_status()
        H = {"X-CSRF-Token": c.cookies["uavatar_csrf"]}
        sid = (await c.post("/api/v1/sessions", json={"mode": "voice"}, headers=H)).json()["id"]
        while (await c.get(f"/api/v1/sessions/{sid}")).json()["status"] == "starting":
            await asyncio.sleep(0.5)
        with wave.open(wav) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        async with websockets.connect(f"ws://127.0.0.1:5173/api/v1/sessions/{sid}/events", max_size=2**24,
                                      additional_headers={**O, "Cookie": f"uavatar_session={c.cookies['uavatar_session']}"}) as ws:
            t0 = None
            done = asyncio.Event()

            async def reader():
                async for m in ws:
                    e = json.loads(m)
                    if t0 and e["type"] in ("transcript.partial", "transcript.processing", "transcript.final", "assistant.thinking",
                                            "session.interrupted", "assistant.finished"):
                        print(f"{time.time() - t0:6.2f}s {e['type']}")
                        if e["type"] == "assistant.finished" and time.time() - t0 > (stop_at or 0):
                            done.set()
            if "--headset" in sys.argv:
                await ws.send(json.dumps({"type": "mic.info", "payload": {"headset": True}}))
            rt = asyncio.create_task(reader())
            await asyncio.sleep(1.5)
            t0 = time.time()
            if stop_at:
                print(f"{stop_at:6.2f}s <- 'Stop...' starts in the audio")
            for i in range(0, len(x), 1600):
                await ws.send(x[i:i + 1600].tobytes())
                await asyncio.sleep(max(0, t0 + (i + 1600) / 16000 - time.time()))
            while not done.is_set() and time.time() - t0 < len(x) / 16000 + 40:
                await ws.send(np.zeros(1600, np.int16).tobytes())
                await asyncio.sleep(0.1)
            rt.cancel()
        print("server audio:", (await c.get(f"/api/v1/sessions/{sid}")).json()["audio"])
        await c.post(f"/api/v1/sessions/{sid}/end", headers=H)


asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4][0].isdigit() else 0))
