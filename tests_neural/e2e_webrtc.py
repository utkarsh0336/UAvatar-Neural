"""End-to-end OpenTalking session test with a REAL WebRTC client (aiortc).
Verifies: API health, session create, WebRTC audio+video tracks, LLM streaming (Nancy gateway), TTS audio,
subtitle events, and interruption. Writes evidence JSON (+ one received video frame PNG) to evidence/<backend>/.

Run with the OpenTalking venv:  opentalking\\.venv\\Scripts\\python.exe tests_neural\\e2e_webrtc.py [--model mock]
"""
import argparse
import asyncio
import json
import os
import time

import httpx
from aiortc import RTCPeerConnection, RTCSessionDescription

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8210")
    ap.add_argument("--model", default="mock")
    ap.add_argument("--avatar", default="")
    ap.add_argument("--text", default="Hi Nancy, please introduce yourself in two sentences.")
    ap.add_argument("--long", default="Please explain in detail, step by step, how to keep a healthy sleep routine.")
    a = ap.parse_args()
    out = os.path.join(ROOT, "evidence", a.model)
    os.makedirs(out, exist_ok=True)
    ev = {"model": a.model, "events": [], "checks": {}}
    t_start = time.perf_counter()

    def rel():
        return round(time.perf_counter() - t_start, 3)

    async with httpx.AsyncClient(base_url=a.api, timeout=60) as c:
        h = (await c.get("/health")).json()
        ev["checks"]["api_health"] = h.get("status") == "ok"
        avatars = (await c.get("/avatars")).json()
        items = avatars if isinstance(avatars, list) else avatars.get("avatars") or avatars.get("items") or []
        ids = [x.get("id") for x in items if isinstance(x, dict)]
        avatar = a.avatar or (ids[0] if ids else None)
        ev["avatar"], ev["avatars_available"] = avatar, ids
        r = await c.post("/sessions", json={"avatar_id": avatar, "model": a.model})
        r.raise_for_status()
        sid = r.json()["session_id"]
        ev["session_id"] = sid

        stats = {"audio_frames": 0, "video_frames": 0, "first_audio": None, "first_video": None,
                 "audio_sr": None, "video_size": None, "audio_times": []}
        pc = RTCPeerConnection()
        pc.addTransceiver("audio", direction="recvonly")
        pc.addTransceiver("video", direction="recvonly")

        async def consume(track):
            saved = False
            while True:
                try:
                    f = await track.recv()
                except Exception:  # noqa: BLE001
                    return
                if track.kind == "audio":
                    stats["audio_frames"] += 1
                    stats["audio_sr"] = f.sample_rate
                    stats["audio_seconds"] = stats.get("audio_seconds", 0.0) + f.samples / f.sample_rate
                    arr = f.to_ndarray()
                    if abs(arr).max() > 200:          # non-silent audio
                        stats["first_audio"] = stats["first_audio"] or rel()
                        stats["audio_times"].append(rel())
                else:
                    stats["video_frames"] += 1
                    stats["first_video"] = stats["first_video"] or rel()
                    stats["video_size"] = (f.width, f.height)
                    if not saved and stats["video_frames"] > 30:
                        f.to_image().save(os.path.join(out, "received_frame.png"))
                        saved = True

        @pc.on("track")
        def on_track(track):
            asyncio.ensure_future(consume(track))

        await pc.setLocalDescription(await pc.createOffer())
        r = await c.post(f"/sessions/{sid}/webrtc/offer",
                         json={"sdp": pc.localDescription.sdp, "type": pc.localDescription.type})
        r.raise_for_status()
        ans = r.json()
        await pc.setRemoteDescription(RTCSessionDescription(sdp=ans["sdp"], type=ans["type"]))
        await c.post(f"/sessions/{sid}/start")

        async def events():
            async with httpx.AsyncClient(base_url=a.api, timeout=None) as ec:
                async with ec.stream("GET", f"/sessions/{sid}/events") as s:
                    name = None
                    async for line in s.aiter_lines():
                        if line.startswith("event:"):
                            name = line[6:].strip()
                        elif line.startswith("data:"):
                            try:
                                data = json.loads(line[5:])
                            except json.JSONDecodeError:
                                data = line[5:].strip()
                            ev["events"].append({"t": rel(), "event": name, "data": data})

        et = asyncio.ensure_future(events())
        await asyncio.sleep(3)

        # Turn 1: full answer
        t_speak = rel()
        await c.post(f"/sessions/{sid}/speak", json={"text": a.text})
        for _ in range(90):
            await asyncio.sleep(1)
            if any(e["event"] in ("speech.ended", "speak.done", "speech.end") and e["t"] > t_speak for e in ev["events"]):
                break
        async def wait_quiet(q=1.5, limit=60):          # playback really finished: no audible audio for q seconds
            t0 = rel()
            while rel() - t0 < limit:
                last = max(stats["audio_times"], default=0)
                if last and rel() - last > q:
                    return
                await asyncio.sleep(0.1)

        await wait_quiet()
        ev["turn1"] = {"speak_at": t_speak, "first_audio_after_s":
                       round(min([t for t in stats["audio_times"] if t > t_speak], default=-1) - t_speak, 3),
                       "audio_seconds": round(stats.get("audio_seconds", 0), 2), "video_frames": stats["video_frames"]}

        # Turn 2: interrupt mid-answer
        t2 = rel()
        await c.post(f"/sessions/{sid}/speak", json={"text": a.long})
        t2_sub = None
        while rel() - t2 < 30:
            t2_sub = next((e["t"] for e in ev["events"] if e["event"] == "speech.media_started" and e["t"] > t2), None)
            if t2_sub and [t for t in stats["audio_times"] if t > t2_sub]:
                break
            await asyncio.sleep(0.05)
        ev["turn2_first_audio_after_s"] = round(min([t for t in stats["audio_times"] if t > t2], default=-1) - t2, 3)
        await asyncio.sleep(2.0)                       # let her speak for 2 s
        t_int = rel()
        r = await c.post(f"/sessions/{sid}/interrupt")
        api_ms = round((rel() - t_int) * 1000)
        await asyncio.sleep(3)
        after = [t for t in stats["audio_times"] if t > t_int]
        last_audio = max(after, default=t_int)
        ev["interrupt"] = {"status": r.status_code, "api_ms": api_ms,
                           "audio_stopped_after_ms": round((last_audio - t_int) * 1000),
                           "audible_frames_after_interrupt": len(after)}
        frames_before = stats["video_frames"]
        await asyncio.sleep(2)
        ev["video_continues_after_interrupt"] = stats["video_frames"] > frames_before

        for _ in range(2):                             # pooled keep-alive may have been closed by the server
            try:
                ev["delete_status"] = (await c.delete(f"/sessions/{sid}")).status_code
                break
            except httpx.TransportError:
                await asyncio.sleep(0.2)
        await pc.close()
        et.cancel()

    s = {k: v for k, v in stats.items() if k != "audio_times"}
    ev["stats"] = s
    names = {e["event"] for e in ev["events"]}
    ev["event_types"] = sorted(n for n in names if n)
    ev["checks"].update({
        "webrtc_video": s["video_frames"] > 0,
        "webrtc_audio_audible": s["first_audio"] is not None,
        "subtitle_events": any("subtitle" in (n or "") or "text" in (n or "") for n in names),
        "interrupt_ok": ev["turn2_first_audio_after_s"] > 0 and ev["interrupt"]["status"] == 200 and ev["interrupt"]["audio_stopped_after_ms"] < 1000,
        "connection_kept_after_interrupt": ev["video_continues_after_interrupt"],
    })
    with open(os.path.join(out, "e2e_webrtc.json"), "w", encoding="utf-8") as fh:
        json.dump(ev, fh, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({"checks": ev["checks"], "stats": s, "turn1": ev["turn1"], "interrupt": ev["interrupt"],
                      "turn2_first_audio_after_s": ev["turn2_first_audio_after_s"],
                      "event_types": ev["event_types"]}, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
