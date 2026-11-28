"""UAV-005 worker pool: one real Nancy bridge process per live website session (owner decision D-ARCH).
Each worker runs tools/bridge/nancy_bridge.py --web-worker on a private 127.0.0.1 port with its own token, so
conversation context, cancellation, microphone input and reply audio can never mix between users. Improvements to
the desktop Nancy reach the website automatically: a new worker always runs the current bridge code."""
import asyncio
import os
import secrets
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import get_settings

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
BRIDGE = os.path.join(REPO, "tools", "bridge", "nancy_bridge.py")


@dataclass
class Worker:
    port: int
    token: str
    proc: subprocess.Popen | None
    started: float = field(default_factory=time.time)
    session_id: str | None = None
    extra: list = field(default_factory=list)      # video: signalling server + Unreal processes
    player_port: int = 0                           # video: signalling player port (127.0.0.1 only)
    unreal_log: str = ""                           # video: this worker's Unreal log (audio-device check)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base, headers={"X-Worker-Token": self.token}, timeout=10)

    def alive(self) -> bool:
        return self.proc is None or self.proc.poll() is None

    def stop(self) -> None:
        for p in self.extra:
            if p.poll() is None:
                p.terminate()
        for p in self.extra:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class WorkerPool:
    def __init__(self):
        self.busy: dict[str, Worker] = {}       # session id -> worker
        self.warm: list[Worker] = []
        self._lock = asyncio.Lock()
        self._starting = 0

    @property
    def max_workers(self) -> int:
        return get_settings().max_voice_sessions

    def capacity_left(self) -> int:
        return self.max_workers - len(self.busy) - self._starting

    async def spawn(self) -> Worker:
        s = get_settings()
        port, token = _free_port(), secrets.token_urlsafe(24)
        os.makedirs(s.worker_log_dir, exist_ok=True)
        env = {**os.environ, "NANCY_WORKER_TOKEN": token, "PYTHONIOENCODING": "utf-8"}
        for k in [k for k in env if k.startswith("UAVATAR_")]:
            env.pop(k)                              # the bridge never sees website secrets
        log = os.path.join(s.worker_log_dir, f"worker_{port}.txt")
        proc = subprocess.Popen([s.bridge_python, BRIDGE, "--web-worker", "--port", str(port), "--log", log],
                                cwd=os.path.dirname(BRIDGE), env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        w = Worker(port, token, proc)
        deadline = time.time() + s.worker_start_timeout
        try:
            return await self._wait_ready(w, deadline)
        except BaseException:                         # incl. cancel: never leave a half-started worker behind
            await asyncio.shield(asyncio.to_thread(w.stop))
            raise

    async def _wait_ready(self, w: "Worker", deadline: float) -> "Worker":
        async with w.client() as c:
            while time.time() < deadline:
                if not w.alive():
                    break
                try:
                    r = await c.get("/mic", timeout=2)        # ready = Whisper + listener loaded, not just HTTP up
                    if r.status_code == 200 and r.json().get("available"):
                        return w
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5)
        raise RuntimeError("worker did not start")

    async def acquire(self, session_id: str) -> Worker:
        """Caller has already reserved capacity with reserve()."""
        try:
            w = None
            while self.warm and w is None:
                cand = self.warm.pop()
                w = cand if cand.alive() else None
            w = w or await self.spawn()
            w.session_id = session_id
            self.busy[session_id] = w
            return w
        finally:
            self._starting -= 1
            asyncio.get_running_loop().create_task(self.keep_warm())

    def reserve(self) -> bool:
        if self.capacity_left() <= 0:
            return False
        self._starting += 1
        return True

    async def release(self, session_id: str) -> None:
        w = self.busy.pop(session_id, None)
        if w:
            w.stop()                                 # never reused: the next user gets a fresh process (no leftovers)
        await self.keep_warm()

    async def keep_warm(self) -> None:
        """Keep one started worker ready so a new session does not wait for model loading."""
        async with self._lock:
            want = get_settings().warm_workers
            if len(self.warm) >= want or self.capacity_left() - len(self.warm) <= 0:
                return
            try:
                self.warm.append(await self.spawn())
            except RuntimeError:
                pass

    def shutdown(self) -> None:
        for w in list(self.busy.values()) + self.warm:
            w.stop()
        self.busy.clear()
        self.warm.clear()


class VideoPool:
    """Live video Nancy (UAV-008): measured capacity on the RTX 3050 is 1 instance (2 hung the GPU). Each video
    session gets its own bridge worker + its own signalling server + its own offscreen Unreal; nothing is shared."""

    def __init__(self):
        self.busy: dict[str, Worker] = {}
        self._starting = 0

    def reserve(self) -> bool:
        if len(self.busy) + self._starting >= get_settings().max_video_sessions:
            return False
        self._starting += 1
        return True

    async def acquire(self, session_id: str) -> Worker:
        s = get_settings()
        try:
            w = await pool.spawn()
            try:
                stream_port, player_port, sfu_port = _free_port(), _free_port(), _free_port()
                logs = s.worker_log_dir
                sig_out = os.path.join(logs, f"signalling_{player_port}.txt")
                wilbur = os.path.join(s.ps_infra_dir, "SignallingWebServer", "dist", "index.js")
                w.extra.append(subprocess.Popen(
                    ["node", os.path.join(os.path.dirname(__file__), "..", "..", "streaming", "wilbur_local.cjs"), wilbur,
                     "--serve", "--player_port", str(player_port), "--streamer_port", str(stream_port), "--sfu_port", str(sfu_port),
                     "--http_root", os.path.join(s.ps_infra_dir, "SignallingWebServer", "www"), "--log_folder", os.path.join(logs, "ps"),
                     "--console_messages", "basic", "--max_players", "1"],
                    stdout=open(sig_out, "w", encoding="utf-8"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
                env = {k: v for k, v in os.environ.items() if not k.startswith("UAVATAR_")}
                env["NANCY_WORKER_TOKEN"] = w.token
                # Unreal must not hold the Bluetooth headset: its stereo mode blocks the browser from opening the
                # headset mic ("Could not start audio source"). The plugin moves its output to this silent device
                # (UAV-022); Pixel Streaming still sends Nancy's voice to the browser.
                env["NANCY_AUDIO_DEVICE"] = s.unreal_audio_device
                w.extra.append(subprocess.Popen(
                    [s.unreal_editor, s.unreal_project, "-game", "-RenderOffScreen", "-ResX=1280", "-ResY=720", "-ForceRes",
                     "-NancyWebWorker", f"-NancyBridgePort={w.port}", "-PixelStreamingInitializeDefaultStreamer=true",
                     "-PixelStreamingAutoStartStream=true", f"-PixelStreamingConnectionURL=ws://127.0.0.1:{stream_port}",
                     "-ExecCmds=t.MaxFPS 30, DisableAllScreenMessages",
                     "-unattended", "-nosplash", f"-abslog={os.path.join(logs, f'unreal_{player_port}.log')}"],
                    env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                w.player_port = player_port
                w.unreal_log = os.path.join(logs, f'unreal_{player_port}.log')
                deadline = time.time() + s.video_start_timeout
                while time.time() < deadline:            # ready = Unreal registered as the streamer
                    if all(p.poll() is None for p in w.extra):
                        with open(sig_out, encoding="utf-8", errors="ignore") as f:
                            if "endpointIdConfirm" in f.read():
                                w.session_id = session_id
                                self.busy[session_id] = w
                                return w
                    else:
                        break
                    await asyncio.sleep(1)
                raise RuntimeError("video worker did not start")
            except BaseException:                     # incl. cancel (End while starting): kill Unreal now
                await asyncio.shield(asyncio.to_thread(w.stop))
                raise
        finally:
            self._starting -= 1

    async def release(self, session_id: str) -> None:
        w = self.busy.pop(session_id, None)
        if w:
            await asyncio.to_thread(w.stop)


pool = WorkerPool()
video_pool = VideoPool()
