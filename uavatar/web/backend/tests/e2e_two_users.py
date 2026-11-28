"""UAV-006 manual check against the RUNNING site (http://127.0.0.1:5173): two signed-in users talk to Nancy at the
same time, each streaming a different WAV as microphone audio. Verifies separate transcripts/audio and measures
latency (end of speech -> first Nancy audio) plus worker RAM/VRAM. No transcript text is printed.
Usage: python -m tests.e2e_two_users <wavA> <wavB> <emailA> <emailB> <password>"""
import asyncio
import json
import subprocess
import sys
import time
import wave

import httpx
import numpy as np
import websockets

BASE = "http://127.0.0.1:5173"
O = {"Origin": BASE}


def load(path):
    with wave.open(path) as w:
        sr, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16)
    if sr != 16000:
        x = np.interp(np.arange(0, len(x) / sr, 1 / 16000), np.arange(len(x)) / sr, x).astype(np.int16)
    return x


async def user(name, wav, email, pw, out):
    async with httpx.AsyncClient(base_url=BASE, headers=O, timeout=30) as c:
        assert (await c.post("/api/v1/auth/login", json={"email": email, "password": pw})).status_code == 200
        r = await c.post("/api/v1/sessions", json={"mode": "voice"}, headers={"X-CSRF-Token": c.cookies["uavatar_csrf"]})
        assert r.status_code == 201, r.text
        sid, t0 = r.json()["id"], time.time()
        while (await c.get(f"/api/v1/sessions/{sid}")).json()["status"] == "starting":
            await asyncio.sleep(0.5)
        res = {"user": name, "worker_ready_s": round(time.time() - t0, 1), "events": []}
        cookie = f"uavatar_session={c.cookies['uavatar_session']}"
        async with websockets.connect(f"ws://127.0.0.1:5173/api/v1/sessions/{sid}/events",
                                      additional_headers={**O, "Cookie": cookie}, max_size=2**24) as ws:
            async def reader():
                async for m in ws:
                    e = json.loads(m)
                    res["events"].append((time.time(), e["type"], e["session_id"], len(e["payload"].get("text", ""))))
            rt = asyncio.create_task(reader())
            await asyncio.sleep(1.5)
            x = np.concatenate([load(wav), np.zeros(16000 * 2, np.int16)])
            for i in range(0, len(x), 1600):
                await ws.send(x[i:i + 1600].tobytes())
                await asyncio.sleep(0.1)
            res["speech_sent_end"] = time.time()
            deadline = time.time() + 90
            while time.time() < deadline and not any(t == "assistant.finished" for _, t, _, _ in res["events"]):
                await ws.send(np.zeros(1600, np.int16).tobytes())
                await asyncio.sleep(0.1)
            rt.cancel()
        await c.post(f"/api/v1/sessions/{sid}/end", headers={"X-CSRF-Token": c.cookies["uavatar_csrf"]})
        res["sid"] = sid
        out.append(res)


def worker_mem():
    ps = subprocess.run(["powershell", "-NoProfile", "-c", "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
                         "Where-Object { $_.CommandLine -like '*--web-worker*' } | ForEach-Object { [int]($_.WorkingSetSize/1MB) }"],
                        capture_output=True, text=True).stdout.split()
    vram = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.strip()
    return ps, vram


async def main():
    wa, wb, ea, eb, pw = sys.argv[1:6]
    print("before: worker RAM MB", *worker_mem())
    out = []
    mon = []

    async def sample():
        while True:
            mon.append(worker_mem())
            await asyncio.sleep(3)
    m = asyncio.create_task(sample())
    await asyncio.gather(user("A", wa, ea, pw, out), user("B", wb, eb, pw, out))
    m.cancel()
    peak = max(mon, key=lambda v: int(v[1] or 0)) if mon else None
    print("peak during: worker RAM MB", peak[0], "VRAM MB", peak[1])
    for r in out:
        ev = r["events"]
        types = [t for _, t, _, _ in ev]
        other = {s for _, _, s, _ in ev} - {r["sid"]}
        heard = [t0 for t0, t, _, _ in ev if t == "transcript.final"]
        audio = [t0 for t0, t, _, _ in ev if t == "assistant.speaking"]
        lat = round(audio[0] - heard[0], 2) if heard and audio else None
        print(f"{r['user']}: worker ready {r['worker_ready_s']}s, heard {types.count('transcript.final')}, audio chunks "
              f"{types.count('assistant.speaking')}, finished {'assistant.finished' in types}, events from other sessions "
              f"{len(other)}, final transcript -> first audio {lat}s")


asyncio.run(main())
