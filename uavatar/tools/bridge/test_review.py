"""Checks for the code-review fixes (2026-11-13). No Unreal, no AI model, no network.
Usage: python test_review.py   (exit code 1 if anything fails)"""
import importlib.util
import json
import os
import sys
import threading
import time

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nancy_bridge as nb  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if detail and not ok else ""))


# ---- stage directions (8): whole directions go, advice qualifiers stay
keep = ["Drink fluids (warm, not hot) and rest.", "Eat protein (lean meat, fish, lentils) every day.",
        "Check the bottle (look for the expiry date).", "Take it **twice a day** with food.",
        "Use a cool compress (gently, for 10 minutes)."]
keep += ["I smile when I hear that.", "(I know) it sounds odd, but it works.", "I nod off when I am tired.",
         "I look at the camera feed to see you.", "I wave goodbye to my patients every evening."]   # real first-person speech stays
for t in keep:
    out = nb.strip_stage(t)
    check(f"keeps advice: {t}", out == t, out)
for t, want in (("(smiles warmly) Hello there!", "Hello there!"), ("*nods* That's right.", "That's right."),
                ("Sure. (pauses) Let me explain.", "Sure. Let me explain."),
                ("(Nancy leans in) Here's the thing.", "Here's the thing."), ("(warmly) Of course.", "Of course."),
                # UAV-024: first person + a long direction (seen on the website with the camera on)
                ("*I smile and look directly at the camera, my own camera view showing a friendly and calm expression* Ah, yes, I can see you.",
                 "Ah, yes, I can see you."), ("(I nod) Yes.", "Yes."),
                # UAV-033: unbracketed first-person narration of her own actions
                ("I look directly at the camera and smile. Yes, I can see you.", "Yes, I can see you."),
                ("I smile warmly. Hello!", "Hello!"), ("I nod. That is right.", "That is right."),
                ("Sure. I lean in and smile gently. Here is how.", "Sure. Here is how.")):
    out = nb.strip_stage(t)
    check(f"removes direction: {t}", out == want, out)

# ---- attributions (9): checked even after a lookup; only names the lookup returned may stay
t = "According to the American Medical Association, sleep matters. According to Wikipedia, adults need 7 hours."
out = nb.guard_attributions(t, ["Wikipedia"])
check("invented source removed after a lookup", "American Medical" not in out and "According to Wikipedia" in out, out)
out = nb.guard_attributions("According to The Hindu, the launch went well.", ["Wikipedia", "The Hindu"])
check("a source the lookup returned stays", "According to The Hindu" in out, out)
out = nb.guard_attributions("A study by Harvard University found that walking helps.", [])
check("no lookup: invented study removed", "Harvard" not in out, out)

# ---- history shape (6): notices never leave two assistant turns in a row / an assistant turn first
h = nb._sanitize_history([{"role": "assistant", "content": "Your timer is up."},
                          {"role": "user", "content": "hi"}, {"role": "user", "content": "are you there?"},
                          {"role": "assistant", "content": "a"}, {"role": "assistant", "content": "b"},
                          {"role": "user", "content": "q"}])
roles = [m["role"] for m in h]
check("history starts with user and alternates", roles == ["user", "assistant", "user"], roles)

# ---- model choice (7): the person's words decide, not Hindi text inside web results
p = {"model": "llama3.2:3b", "model_hi": "gemma3:4b", "_user_text": "Who won the election?"}
msgs = [{"role": "user", "content": "Web results: [1] source: BBC Hindi | चुनाव परिणाम ...\n\nQuestion: Who won the election?"}]
check("English question with Hindi web text -> English model", nb.pick_model(p, msgs) == "llama3.2:3b")
check("Hindi question -> Hindi model", nb.pick_model(dict(p, _user_text="चुनाव किसने जीता?"), msgs) == "gemma3:4b")

# ---- mic events (1): ids keep counting after trimming; a restarted bridge resyncs the app
nb.MIC.update(events=[], seq=0)
with nb.LOCK:
    for i in range(1000):
        nb.add_event({"kind": "noise"})


class _Srv:
    server_address = ("127.0.0.1", 8765)


def mic_get(start):
    h = nb.Handler.__new__(nb.Handler)
    h.path = f"/mic?from={start}"
    h.server = _Srv()
    h.headers = {"Host": "127.0.0.1:8765"}
    out = {}
    h._send = lambda obj, code=200: out.update(obj=obj, code=code)
    h.do_GET()
    return out["obj"]


r = mic_get(990)
check("after 1000 events, 'from 990' still returns events", [e["id"] for e in r["events"]] == list(range(990, 1000))
      and r["next"] == 1000, r["next"])
with nb.LOCK:
    nb.add_event({"kind": "utterance", "text": "hello"})
r = mic_get(1000)
check("a new event after trimming arrives", len(r["events"]) == 1 and r["events"][0]["text"] == "hello")
r = mic_get(5000)
check("position beyond the newest event (bridge restarted) -> resync, no replay", r["events"] == [] and r["next"] == 1001)

# ---- local-only access (M5) and bad input (13)
def req(path, host="127.0.0.1:8765", origin=None, method="GET", body=None):
    h = nb.Handler.__new__(nb.Handler)
    h.path, h.server = path, _Srv()
    h.headers = {"Host": host, **({"Origin": origin} if origin else {})}
    if body is not None:
        import io
        raw = json.dumps(body).encode()
        h.headers["Content-Length"] = str(len(raw))
        h.rfile = io.BytesIO(raw)
    out = {}
    h._send = lambda obj, code=200: out.update(obj=obj, code=code)
    (h.do_GET if method == "GET" else h.do_POST)()
    return out


check("web page (Origin header) refused", req("/permissions", origin="https://evil.example")["code"] == 403)
check("DNS-rebinding Host refused", req("/permissions", host="evil.example:8765")["code"] == 403)
check("the app (no Origin, 127.0.0.1) allowed", req("/permissions")["code"] == 200)
check("/poll?job=abc -> 400", req("/poll?job=abc")["code"] == 400)
check("JSON body that is not an object -> handled", req("/cancel", method="POST", body=[1, 2])["code"] == 200)

# ---- run_job never stuck "thinking" (M3); reset generation (3/M4); notice pairing (6)
nb.STATE["config"] = nb.load_config()
nb.STATE["provider"] = "none_test"
nb.STATE["config"]["providers"]["none_test"] = {"type": "slow_test"}
nb.STATE["config"]["tts"] = {"active": "none"}
nb.STATE["config"]["web_lookup"] = "off"
gate = threading.Event()


def slow_adapter(p, messages, cancel):
    gate.wait(5)
    yield "Here is the answer."


nb.ADAPTERS["slow_test"] = slow_adapter
nb.STATE["history"].clear()
j = nb.start_job("What is a fever?")
time.sleep(0.2)
nb.STATE["gen"] += 1                                    # what /reset does (plus cancel + clear)
nb.STATE["history"].clear()
gate.set()
time.sleep(0.5)
check("reply that was running during Reset does not reach the new session", nb.STATE["history"] == [],
      nb.STATE["history"])

gate.clear()
nb.STATE["gen"] = 0
j = nb.start_job("", notice="Your timer for 1 minute is up.")
time.sleep(0.5)
roles = [m["role"] for m in nb.STATE["history"]]
check("notice stored as a user/assistant pair", roles == ["user", "assistant"], nb.STATE["history"])

real_persona = nb.persona
nb.persona = lambda style=None: (_ for _ in ()).throw(RuntimeError("persona file missing"))
j = nb.start_job("hello")
time.sleep(0.5)
st = nb.STATE["jobs"][j]
check("a failure before the AI call ends the reply as an error (not 'thinking' forever)",
      st["state"] == "error" and st["audio_done"], st["state"])
nb.persona = real_persona

# ---- second review (2026-11-13)
for t, want in (("(with a warm smile) Hello!", "Hello!"), ("(a gentle nod) Yes.", "Yes."), ("*a soft laugh* Sure.", "Sure."),
                ("(a small, warm smile) Of course.", "Of course.")):
    out = nb.strip_stage(t)
    check(f"removes short direction: {t}", out == want, out)
for t in ("(warm, not hot) water", "Use a warm compress (not hot) twice a day."):
    check(f"still keeps: {t}", nb.strip_stage(t) == t, nb.strip_stage(t))
out = nb.guard_attributions("According to the BBC, it rained. According to Indian Express, prices rose.",
                            ["Wikipedia", "BBC News", "The Indian Express"])
check("real sources kept with loose names (BBC / Indian Express)", "BBC" in out and "Indian Express" in out, out)

# late /cancel for an older reply must not stop the current one
gate.clear()
nb.STATE["gen"] = 0
j_old = nb.start_job("first question")
j_new = nb.start_job("second question")
r = req("/cancel", method="POST", body={"job": j_old})
check("late cancel naming an older reply is ignored", r["obj"].get("ignored") is True and not nb.STATE["cancel"].is_set())
r = req("/cancel", method="POST", body={"job": j_new})
check("cancel naming the current reply cancels it", nb.STATE["cancel"].is_set())
gate.set()
time.sleep(0.5)

# a message accepted before a Reset is never answered or recorded in the new session
gate.clear()
nb.STATE["history"].clear()
gen_before = nb.STATE["gen"]
nb.STATE["gen"] += 1                                    # Reset arrives right after the message was accepted
j = nb.run_job.__wrapped__ if hasattr(nb.run_job, "__wrapped__") else None
nb.STATE["jobs"][999] = {"state": "thinking", "text": "", "error": "", "first_token_ms": None, "total_ms": None,
                         "audio": [], "audio_done": False}
nb.run_job(999, "message sent just before Reset", None, None, gen_before, nb.threading.Event())
check("message from before Reset dropped (not answered, not recorded)",
      nb.STATE["jobs"][999]["state"] == "cancelled" and nb.STATE["history"] == [], nb.STATE["jobs"][999]["state"])
gate.set()

# ---- third review (2026-11-13)
import actions as act  # noqa: E402
ask_cfg = {"integration": {"actions": {"timer": "ask"}}}
act._cancel_timers()
act.handle("set a timer for 3 minutes", ask_cfg)
req("/reset", method="POST", body={})
check("Reset forgets an open 'Shall I ...?' question", act._pending is None)

act.handle("set a timer for 3 minutes", ask_cfg)
nb.STATE["config"]["integration"] = {"actions": {"timer": "ask"}}
ev = nb.threading.Event()
ev.set()                                                # the reply was cancelled / a newer message came
nb.STATE["jobs"][998] = {"state": "thinking", "text": "", "error": "", "first_token_ms": None, "total_ms": None,
                         "audio": [], "audio_done": False}
nb.run_job(998, "yes", None, None, nb.STATE["gen"], ev)
check("a cancelled 'yes' does not carry out the action", nb.STATE["jobs"][998]["state"] == "cancelled"
      and not act.timers_left(), act.timers_left())
act._cancel_timers()
act.clear_pending()

gate.clear()
jobs = []
ja = nb.start_job("message A")
time.sleep(0.1)
th = [nb.threading.Thread(target=lambda m=m: jobs.append(nb.start_job(m))) for m in ("message B", "message C")]
for t_ in th:
    t_.start()
    time.sleep(0.05)
for t_ in th:
    t_.join()
gate.set()
time.sleep(1.0)
latest = max(jobs)
states = {j: nb.STATE["jobs"][j]["state"] for j in [ja] + jobs}
check("two messages within a second: only the newest reply runs, the others are cancelled",
      states[latest] == "done" and all(st == "cancelled" for j, st in states.items() if j != latest), states)

out = nb.guard_attributions("According to the Indian Medical Association, A. According to Cleveland Clinic, B. "
                            "According to the Indian Express, C. According to Mayo Clinic, D.",
                            ["The Indian Express", "Mayo Clinic", "Wikipedia"])
check("one shared word is not enough (Indian Medical Association, Cleveland Clinic removed)",
      "Medical" not in out and "Cleveland" not in out and "Indian Express" in out and "Mayo Clinic" in out, out)
t = "Don't just *look* at the label."
check("a single word between asterisks stays (emphasis)", nb.strip_stage(t) == t, nb.strip_stage(t))

calls_mi = []
real_mic_init = nb.mic_init
nb.mic_init = lambda: calls_mi.append(1)
nb.MIC.update(_failed=True, _restarting=False, available=False, state="error")
r = req("/mic", method="POST", body={"enabled": True})
time.sleep(0.2)
check("a dead microphone reconnects when the session starts (Start)", calls_mi == [1] and r["obj"]["state"] == "reconnecting",
      r["obj"])
nb.mic_init = real_mic_init
nb.MIC.update(_failed=False, _restarting=False)

# ---- fifth review (2026-11-13)
# (2) the message allowed to run is always the newest job id. Made deterministic: message B is slow exactly where
# the old code checked the session between its two locked steps, so message C overtakes it there.
class _SlowGen(dict):
    def __getitem__(self, k):
        if k == "gen" and threading.current_thread().name == "slowB":
            n = getattr(threading.current_thread(), "gen_reads", 0) + 1
            threading.current_thread().gen_reads = n
            if n == 2:
                time.sleep(0.3)
        return dict.__getitem__(self, k)


gate.clear()
nb.STATE["gen"] = 0
_orig_state = nb.STATE
nb.STATE = _SlowGen(_orig_state)
ids = {}
tb = threading.Thread(target=lambda: ids.__setitem__("B", nb.start_job("message B")), name="slowB")
tb.start()
time.sleep(0.1)
ids["C"] = nb.start_job("message C")
tb.join()
newest = nb.STATE["job"]
alive = nb.STATE["cancel"]
_orig_state.update(nb.STATE)
nb.STATE = _orig_state
gate.set()
time.sleep(0.8)
st5 = {k: nb.STATE["jobs"][v]["state"] for k, v in ids.items()}
check("the reply that runs has the newest job id (a /cancel naming the current job reaches it)",
      ids["C"] == newest and st5["C"] == "done" and st5["B"] == "cancelled", (ids, newest, st5))

# (3) a message overtaken before it starts still counts: "My daughter is 3" -> "How much paracetamol?"
nb.STATE["history"].clear()
nb.STATE["jobs"][997] = {"state": "thinking", "text": "", "error": "", "first_token_ms": None, "total_ms": None,
                         "audio": [], "audio_done": False}
ev = threading.Event()
ev.set()
nb.run_job(997, "My daughter is 3", None, None, nb.STATE["gen"], ev)
check("an overtaken message is kept in the history as said, reply '(interrupted)'",
      nb.STATE["history"] == [{"role": "user", "content": "My daughter is 3"},
                              {"role": "assistant", "content": "(interrupted)"}], nb.STATE["history"])
nb.STATE["history"].clear()
nb.STATE["gen"] += 1
nb.run_job(997, "said before Reset", None, None, nb.STATE["gen"] - 1, ev)
check("...but not one from before a Reset", nb.STATE["history"] == [], nb.STATE["history"])

# (8) the reconnect sees the microphone state the app just asked for
seen = []
real_mic_init = nb.mic_init
nb.mic_init = lambda: seen.append(nb.MIC["enabled"])
nb.MIC.update(enabled=False, _failed=True, _restarting=False, available=False, state="no microphone")
req("/mic", method="POST", body={"enabled": True})
time.sleep(0.3)
check("Start: the reconnect starts with the microphone ON", seen == [True], seen)
nb.mic_init = real_mic_init

# (9 / list 2, 5) a stopped listener's worker thread ends; a reconnect stops the old listener
import listen  # noqa: E402
base = threading.active_count()
ls = [listen.Listener(lambda a, quick=False: ("", "en", 1.0), background=True) for _ in range(5)]
grown = threading.active_count() - base
for li in ls:
    li.stop()
time.sleep(0.3)
check("listener.stop() ends its worker thread (no thread left per reconnect)",
      grown == 5 and threading.active_count() == base, (grown, threading.active_count() - base))


class _FakeLive:
    def __init__(self, *a, has_mic=True):
        self.error, self.listener, self.enabled, self.has_mic = None, None, False, has_mic

    def available(self):
        if not self.has_mic:
            self.error = "no input device"
        return self.has_mic

    def start(self):
        threading.Timer(0.3, lambda: setattr(self, "error", "device unplugged")).start()


class _OldListener:
    stopped = False

    def stop(self):
        _OldListener.stopped = True


real_live, real_file = listen.LiveInput, listen.FileInput
os.environ.pop("NANCY_MIC_TEST", None)
listen.LiveInput = _FakeLive
nb.MIC.update(_listener=_OldListener(), _transcriber=lambda a, quick=False: ("", "en", 1.0), enabled=True)
base = threading.active_count()
nb.mic_init()                                       # returns once the fake device "unplugs"
time.sleep(0.3)
check("a reconnect stops the old listener, and a failed microphone stops its own listener",
      _OldListener.stopped and threading.active_count() == base and nb.MIC["_failed"],
      (_OldListener.stopped, threading.active_count() - base, nb.MIC.get("state")))

# (list 2, 4) no microphone at start-up -> Start tries again (a microphone plugged in later is found)
listen.LiveInput = lambda *a: _FakeLive(has_mic=False)
nb.MIC.update(_failed=False, available=True, state="off")
nb.mic_init()
check("no microphone: marked failed, so Start reconnects", nb.MIC["_failed"] is True and nb.MIC["available"] is False,
      dict((k, nb.MIC.get(k)) for k in ("_failed", "available", "state")))
calls_mi = []
nb.mic_init = lambda: calls_mi.append(1)
req("/mic", method="POST", body={"enabled": True})
time.sleep(0.3)
check("...and Start then looks for the microphone again", calls_mi == [1], calls_mi)
nb.mic_init = real_mic_init
listen.LiveInput, listen.FileInput = real_live, real_file
nb.MIC.update(_failed=False, _restarting=False)

# (6) image steps: no NANCY_PYTHON -> the Python on PATH (still checked for OpenCV)
import subprocess  # noqa: E402
env = {k: v for k, v in os.environ.items() if k != "NANCY_PYTHON"}
r6 = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, r'" + os.path.join(HERE, "..", "nancy") +
                     "'); import system_python; print('PY=' + system_python.find({}))"],
                    capture_output=True, text=True, env=env, timeout=120)
if "OpenCV (cv2) cannot be imported" in r6.stderr:
    print("SKIP system Python fallback: the Python on PATH has no OpenCV on this machine")
else:
    check("system Python: falls back to the one on PATH when NANCY_PYTHON is not set",
          r6.returncode == 0 and "PY=" in r6.stdout, (r6.stdout[-200:], r6.stderr[-300:]))

# ---- sixth review (2026-11-13)
import numpy as np  # noqa: E402
# (8) a stopped listener does not go on transcribing what was queued (it would slow the new one down)
done_after = []
stopping = threading.Event()


def _slow_tr(a, quick=False):
    time.sleep(0.15)
    if stopping.is_set():
        done_after.append(1)
    return ("words", "en", 1.0)


li = listen.Listener(_slow_tr, background=True)
for _ in range(6):
    z = np.zeros(1600, np.float32)
    li._put(1, ("final", 0, (z, z), (1600, False, False, 0, None, False)))
time.sleep(0.05)                                   # the worker is busy with the first one
stopping.set()
li.stop()
time.sleep(1.2)
check("a stopped listener drops its queued audio (at most the one in progress finishes)",
      len(done_after) <= 1, f"{len(done_after)} transcribed after stop()")


# (9) an error after the listener was made (outer except) still stops it and forgets the device
class _BadLive(_FakeLive):
    def start(self):
        raise RuntimeError("driver refused the stream")


listen.LiveInput = _BadLive
nb.MIC.pop("_listener", None)
nb.MIC.update(_transcriber=lambda a, quick=False: ("", "en", 1.0), enabled=True)
base = threading.active_count()
nb.mic_init()
time.sleep(0.3)
check("microphone error while starting: listener stopped, device forgotten, no thread left",
      threading.active_count() == base and "_live" not in nb.MIC and "_listener" not in nb.MIC
      and nb.MIC["_failed"] is True,
      (threading.active_count() - base, "_live" in nb.MIC, "_listener" in nb.MIC, nb.MIC.get("error")))
listen.LiveInput = real_live
nb.MIC.update(_failed=False, _restarting=False)

# (7) PATH fallback: never the Microsoft Store stub (WindowsApps\python.exe) or the py launcher
import tempfile  # noqa: E402
fake_root = tempfile.mkdtemp()
for sub, exe in (("WindowsApps", "python.exe"), ("launcher", "py.exe")):
    os.makedirs(os.path.join(fake_root, sub))
    open(os.path.join(fake_root, sub, exe), "wb").close()
env7 = {k: v for k, v in os.environ.items() if k != "NANCY_PYTHON"}
env7["PATH"] = os.pathsep.join([os.path.join(fake_root, "WindowsApps"), os.path.join(fake_root, "launcher"),
                                os.environ.get("SystemRoot", r"C:\Windows")])
r7 = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, r'" + os.path.join(HERE, "..", "nancy") +
                     "'); import system_python; print('PY=' + system_python.find({}))"],
                    capture_output=True, text=True, env=env7, timeout=60)
check("PATH fallback skips the Store stub and the py launcher (none left -> clear message)",
      "PY=" not in r7.stdout and "none on PATH" in r7.stderr, (r7.stdout[-200:], r7.stderr[-200:]))
import shutil as _sh  # noqa: E402
_sh.rmtree(fake_root, ignore_errors=True)

# ---- seventh review (2026-11-13)
# (8) /mic off while the microphone is half set up (device known, listener not) -> no KeyError / 500
class _Dev:
    enabled = True


nb.MIC["_live"] = _Dev()
nb.MIC.pop("_listener", None)
nb.MIC.update(available=True, _failed=False, _restarting=False)
r8 = req("/mic", method="POST", body={"enabled": False})
check("/mic off while the listener is not there yet: answered (no 500)", r8["code"] == 200, r8)
nb.MIC.pop("_live", None)

# (2) the app is told when a transcription is still queued / running (a long turn on a busy CPU)
class _BusyListener:
    def transcribing(self):
        return True

    def reset_turn(self):
        pass


nb.MIC["_listener"] = _BusyListener()
r2 = req("/mic?from=0")
check("/mic reports a transcription still in progress", r2["obj"].get("transcribing") is True,
      {k: v for k, v in r2["obj"].items() if k != "events"})
nb.MIC.pop("_listener", None)

# (7 / QA 2) every listener numbers its turns from its own range: ids never repeat after a reconnect
l_a = listen.Listener(lambda a, quick=False: ("", "en", 1.0), background=True)
l_b = listen.Listener(lambda a, quick=False: ("", "en", 1.0), background=True)
check("a new listener's turn ids do not restart where the old one's began",
      l_a._turn_seq != l_b._turn_seq and 0 <= max(l_a._turn_seq, l_b._turn_seq) < 2 ** 31 - 10 ** 6,
      (l_a._turn_seq, l_b._turn_seq))
l_a.stop()
l_b.stop()

# (log) "log_speech": false -> the log never contains what people said
import contextlib  # noqa: E402
import io  # noqa: E402
nb.STATE["config"]["log_speech"] = False
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    nb.log("heard (en, confidence 0.9): " + nb.said("my blood pressure is high"))
    gate.set()
    jl = nb.start_job("my blood pressure is high")
    time.sleep(0.4)
check("log_speech off: what people say is not written to the log", "blood" not in buf.getvalue(), buf.getvalue()[-300:])
nb.STATE["config"]["log_speech"] = True

# (10) image steps: the first python.exe on PATH without OpenCV does not block a working one later on PATH
import shutil as _sh2  # noqa: E402
noncv = tempfile.mkdtemp()
_sh2.copy(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"),
          os.path.join(noncv, "python.exe"))                 # an exe that cannot import cv2
real_py = os.environ.get("NANCY_PYTHON") or ""          # this PC's Python with OpenCV (setx NANCY_PYTHON)
if real_py and os.path.isfile(real_py) and subprocess.run([real_py, "-c", "import cv2"], capture_output=True).returncode == 0:
    env10 = {k: v for k, v in os.environ.items() if k != "NANCY_PYTHON"}
    env10["PATH"] = os.pathsep.join([noncv, os.path.dirname(real_py), os.environ.get("SystemRoot", r"C:\Windows")])
    r10 = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, r'" + os.path.join(HERE, "..", "nancy") +
                          "'); import system_python; print('PY=' + system_python.find({}))"],
                         capture_output=True, text=True, env=env10, timeout=120)
    check("PATH fallback: skips a Python without OpenCV and finds the next one",
          r10.returncode == 0 and os.path.dirname(real_py).lower() in r10.stdout.lower(), (r10.stdout[-200:], r10.stderr[-200:]))
else:
    print("SKIP PATH fallback test: no Python with OpenCV on this machine")
_sh2.rmtree(noncv, ignore_errors=True)

# ---- eighth review (2026-11-13)
# (2 / QA 1 / 9) "log_speech": false -> NO log line repeats what people said: heard, accepted, the action reply
# (reminder text, note text), the timer notice. Every line written during the run is checked.
notes_tmp = tempfile.mkdtemp()
nb.STATE["config"]["log_speech"] = False
nb.STATE["config"]["integration"] = {"actions": {"timer": "allow", "note": "allow"}, "notes_dir": notes_tmp}
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    nb.log_heard({"lang": "en", "confidence": 0.9, "text": "my insulin dose is 12 units " + "x" * 100})
    gate.set()
    for msg in ("Remind me in 10 minutes to take my insulin", "Take a note my blood pressure is 150 over 95"):
        nb.start_job(msg)
        time.sleep(0.6)
    nb.start_job("", notice="Your reminder for 10 minutes is up. Take my insulin.")
    nb.push_notice("Your reminder for 10 minutes is up. Take my insulin.")
    time.sleep(0.6)
act._cancel_timers()
out8 = buf.getvalue()
check("log_speech off: no log line has the person's words (heard, accepted, reminder, note, notice)",
      not any(w in out8.lower() for w in ("insulin", "blood", "150")), [ln for ln in out8.splitlines()
                                                                          if "insulin" in ln.lower() or "blood" in ln.lower()])
check("log_speech off: the length of what was heard is the full length (not cut to 80)", "<128 chars" in out8,
      [ln for ln in out8.splitlines() if "heard" in ln])
check("log_speech() reads the setting", nb.log_speech() is False)
nb.STATE["config"]["log_speech"] = True
check("...and is on when the setting says so", nb.log_speech() is True)
cfg_file = json.load(open(os.path.join(HERE, "bridge_config.json"), encoding="utf-8"))
check("bridge_config.json states log_speech explicitly", "log_speech" in cfg_file, sorted(cfg_file))
_sh2.rmtree(notes_tmp, ignore_errors=True)

# (review 8 #4, 9 #8, 10 #3) /mic reports the LISTENER's own state: "hearing" exactly while it is in a turn. Nothing
# separate to get stuck: a turn cut off by mic-off / an error / a reconnect cannot leave "hearing" behind.
class _StateListener:
    state = "idle"

    def transcribing(self):
        return False

    def reset_turn(self):
        self.state = "idle"


sl = _StateListener()
nb.MIC.update(enabled=True, available=True, state="hearing", _listener=sl)   # a stale "hearing" left from before
st_idle = req("/mic?from=0")["obj"]["state"]
sl.state = "hearing"
st_hear = req("/mic?from=0")["obj"]["state"]
req("/mic", method="POST", body={"enabled": False})                         # the session is switched off mid-turn
req("/mic", method="POST", body={"enabled": True})
st_after = req("/mic?from=0")["obj"]["state"]
nb.MIC.pop("_listener", None)
check("/mic state follows the listener: listening when idle, hearing in a turn, not stuck after mic off",
      (st_idle, st_hear, st_after) == ("listening", "hearing", "listening"), (st_idle, st_hear, st_after))

# (5) /mic carries the bridge's boot id: the app sees a restart even when the new event count is past its position
r5 = req("/mic?from=0")
check("/mic reports a boot id (changes when the bridge restarts)", isinstance(r5["obj"].get("boot"), int)
      and r5["obj"]["boot"] == nb.BOOT_ID, {k: v for k, v in r5["obj"].items() if k != "events"})

# (7 / 8) system Python search: a Python that hangs on "import cv2" is skipped; the chosen one is started once
sp_dir = os.path.join(HERE, "..", "nancy")
sys.path.insert(0, sp_dir)
import system_python as spy  # noqa: E402
spy.CACHE_FILE = os.path.join(tempfile.mkdtemp(), "system_python.json")   # tests never touch the real one


def _forget():
    """Each system-Python test starts from nothing: no search done, nothing remembered on disk."""
    spy._checked.clear()
    spy._found.clear()
    try:
        os.remove(spy.CACHE_FILE)
    except OSError:
        pass

calls8 = []
real_run = spy.subprocess.run


def fake_run(cmd, *a, **k):
    calls8.append(cmd[0])
    if "hang" in cmd[0]:
        raise subprocess.TimeoutExpired(cmd, k.get("timeout", 60))
    return subprocess.CompletedProcess(cmd, 0, "4.10.0", "")


spy.subprocess.run = fake_run
real_on_path = spy._on_path
spy._on_path = lambda: iter([os.path.join("hang", "python.exe"), sys.executable])
real_env = os.environ.pop("NANCY_PYTHON", None)
spy._checked.clear()
try:
    got = spy.find({})
    err = ""
except BaseException as e:  # noqa: BLE001 - the old code crashes here
    got, err = None, repr(e)[:120]
spy.subprocess.run, spy._on_path = real_run, real_on_path
if real_env is not None:
    os.environ["NANCY_PYTHON"] = real_env
check("a Python that hangs on 'import cv2' is skipped (the next one is used)", got == sys.executable, err or got)
check("the chosen Python is checked once (not started again)", calls8.count(sys.executable) == 1, calls8)

# (10) turn ids: one documented range, always below 2^31 (the app stores them as int32)
check("turn ids: one range constant, the largest id stays below 2^31",
      hasattr(listen, "TURN_ID_BASES") and hasattr(listen, "TURN_ID_RANGE")
      and listen.TURN_ID_BASES * listen.TURN_ID_RANGE < 2 ** 31 - 1,
      [n for n in dir(listen) if n.startswith("TURN")])

# ---- ninth review (2026-11-14)

# events carry the bridge's clock ("at"), /mic carries "now": the app judges Stop by when things happened
l9 = listen.Listener(lambda a, quick=False: ("", "en", 1.0), background=True)
l9._emit("speech_end", turn=1)
ev9 = l9.events.get(timeout=1)
l9.stop()
r9 = req("/mic?from=0")
check("listener events carry 'at' (bridge clock) and /mic carries 'now'",
      abs(ev9.get("at", 0) - time.time()) < 5 and abs(r9["obj"].get("now", 0) - time.time()) < 5,
      (ev9.get("at"), r9["obj"].get("now")))

# (4) "transcribing" is reported only while a transcription really progresses: a hung one stops counting
hang = threading.Event()
lh = listen.Listener(lambda a, quick=False: (hang.wait(10), ("", "en", 1.0))[1], background=True)
lh.HUNG_AFTER = 1.0
z = np.zeros(1600, np.float32)
lh._put(1, ("final", 0, (z, z), (1600, False, False, 0, None, False)))      # (rest, whole), (..., stopped, parts)
time.sleep(0.5)
busy_early = lh.transcribing()
time.sleep(1.2)
busy_late = lh.transcribing()
hang.set()
lh.stop()
check("a transcription counts as running, a hung one (over the limit) no longer does", busy_early and not busy_late,
      (busy_early, busy_late))

# (9 / 10) the PATH search is done once: a second find() neither searches nor starts any Python again
calls9 = []


def fake_run9(cmd, *a, **k):
    calls9.append(cmd[0])
    if "hang" in cmd[0]:
        raise subprocess.TimeoutExpired(cmd, k.get("timeout", 60))
    return subprocess.CompletedProcess(cmd, 0, "4.10.0", "")


spy.subprocess.run = fake_run9
spy._on_path = lambda: iter([os.path.join("hang", "python.exe"), sys.executable])
real_env = os.environ.pop("NANCY_PYTHON", None)
_forget()
p1, p2 = spy.find({}), spy.find({})
spy.subprocess.run, spy._on_path = real_run, real_on_path
if real_env is not None:
    os.environ["NANCY_PYTHON"] = real_env
check("system Python: the PATH search runs once (a hanging Python is not waited for again)",
      p1 == p2 == sys.executable and calls9 == [os.path.join("hang", "python.exe"), sys.executable], calls9)

# (review 10 #8) no Python on PATH has OpenCV: each is started ONCE (the error message reuses the first result),
# each with a short timeout
calls10, timeouts10 = [], []


def fake_run10(cmd, *a, **k):
    calls10.append(cmd[0])
    timeouts10.append(k.get("timeout"))
    return subprocess.CompletedProcess(cmd, 1, "", "No module named 'cv2'")


spy.subprocess.run = fake_run10
spy._on_path = lambda: iter([sys.executable, os.path.join("other", "python.exe")])
real_env = os.environ.pop("NANCY_PYTHON", None)
_forget()
try:
    spy.find({})
    msg10 = ""
except SystemExit as e:
    msg10 = str(e)
spy.subprocess.run, spy._on_path = real_run, real_on_path
spy._found.clear()
if real_env is not None:
    os.environ["NANCY_PYTHON"] = real_env
check("no Python with OpenCV: each candidate started once, with a short timeout, and the error says why",
      calls10 == [sys.executable, os.path.join("other", "python.exe")] and all(t and t <= 15 for t in timeouts10)
      and "cv2" in msg10, (calls10, timeouts10, msg10[:80]))

# ---- eleventh review (2026-11-14)
# (6) mic_init replaces / removes the device and the listener only while holding LOCK (a /mic off at the same time
# then always sees a consistent pair). Checked by watching every change of those two entries.
unlocked = []


class _WatchedMic(dict):
    def _note(self, k):
        if k in ("_live", "_listener") and not nb.LOCK.locked():
            unlocked.append(k)

    def __setitem__(self, k, v):
        self._note(k)
        dict.__setitem__(self, k, v)

    def pop(self, k, *d):
        self._note(k)
        return dict.pop(self, k, *d)

    def update(self, *a, **kw):
        for k in dict(*a, **kw):
            self._note(k)
        dict.update(self, *a, **kw)


real_mic = nb.MIC
nb.MIC = _WatchedMic(real_mic)
nb.MIC.update  # noqa: B018
listen.LiveInput = _FakeLive
nb.MIC["_transcriber"] = lambda a, quick=False: ("", "en", 1.0)
dict.__setitem__(nb.MIC, "_listener", _OldListener())
nb.mic_init()                                      # starts, then the fake device "unplugs" (error path)
time.sleep(0.3)
listen.LiveInput = _BadLive
nb.mic_init()                                      # an error while starting (outer except)
listen.LiveInput = real_live
real_mic.clear()
real_mic.update(dict(nb.MIC))
nb.MIC = real_mic
nb.MIC.update(_failed=False, _restarting=False)
check("mic_init changes the device / listener only under LOCK", unlocked == [], unlocked)

# (9) the PATH search skips duplicate entries (same folder twice, other case) and remembers the chosen Python on
# disk: the next tool start checks nothing again
calls11 = []


def fake_run11(cmd, *a, **k):
    calls11.append(cmd[0])
    if os.path.normcase(cmd[0]).startswith(os.path.normcase(dup_dir)):
        return subprocess.CompletedProcess(cmd, 1, "", "No module named 'cv2'")   # the duplicated one has no OpenCV
    return subprocess.CompletedProcess(cmd, 0, "4.10.0\n" + HERE + "\n", "")       # version + the cv2 folder


dup_dir = tempfile.mkdtemp()
open(os.path.join(dup_dir, "python.exe"), "wb").close()
env_path = os.environ.get("PATH", "")
real_env = os.environ.pop("NANCY_PYTHON", None)
os.environ["PATH"] = os.pathsep.join([dup_dir, dup_dir.upper(), dup_dir + os.sep, os.path.dirname(sys.executable)])
spy.subprocess.run = fake_run11
cache_tmp = os.path.join(tempfile.mkdtemp(), "system_python.json")
real_cache = getattr(spy, "CACHE_FILE", None)
spy.CACHE_FILE = cache_tmp
_forget()
first = spy.find({})
n_first = len(calls11)
spy._checked.clear()                                   # as if the next tool started (a new process)
spy._found.clear()
second = spy.find({})
spy.subprocess.run = real_run
os.environ["PATH"] = env_path
if real_env is not None:
    os.environ["NANCY_PYTHON"] = real_env
if real_cache is not None:
    spy.CACHE_FILE = real_cache
_forget()
_sh2.rmtree(dup_dir, ignore_errors=True)
check("PATH search: a folder listed twice is checked once; the next start uses the remembered Python",
      first == second and os.path.normcase(first) == os.path.normcase(sys.executable) and n_first == 2
      and len(calls11) == 2, (n_first, len(calls11), calls11))

# (8) Stop is judged by the BRIDGE on its own clock: /cancel {"stop": true} marks every turn still being spoken;
# that turn's speech_end then says whether the person had stopped before the press (no app clock estimate)
def judged(turn, silence, wait_before_stop=0.0, second_stop_after=None):
    nb.judge_turn({"kind": "speech_start", "turn": turn, "at": time.time() - 0.05})   # real events carry their time
    time.sleep(wait_before_stop)
    req("/cancel", method="POST", body={"stop": True})
    if second_stop_after is not None:
        time.sleep(second_stop_after)
        req("/cancel", method="POST", body={"stop": True})
    e = {"kind": "speech_end", "turn": turn, "at": time.time(), "silence": silence}
    nb.judge_turn(e)
    return e.get("stopped_before_stop")


j1 = judged(9001, silence=1.5)                       # quiet for 1.5 s when the end was decided: stopped before Stop
j2 = judged(9002, silence=0.3, wait_before_stop=0.0, second_stop_after=1.2)   # still talking at the first Stop
nb.judge_turn({"kind": "speech_start", "turn": 9003})
req("/cancel", method="POST", body={})               # barge-in / a plain cancel: not the person's Stop
e3 = {"kind": "speech_end", "turn": 9003, "at": time.time(), "silence": 0.1}
nb.judge_turn(e3)
check("the bridge judges Stop itself: kept if stopped before, dropped if still talking at the FIRST Stop, "
      "no verdict without a Stop", (j1, j2, "stopped_before_stop" in e3) == (True, False, False), (j1, j2, e3))

# ---- twelfth review (2026-11-14)
# (1) the bridge forgets the turns being spoken when the mic is switched off / the listener is replaced (no stale ids
# piling up), and a reused turn id starts without an old Stop time
nb.MIC.update(enabled=True, available=True)
nb.judge_turn({"kind": "speech_start", "turn": 7001})
req("/mic", method="POST", body={"enabled": False})            # mic off mid-sentence: that turn never ends
stale_after_off = sorted(nb.speaking_turns())
req("/mic", method="POST", body={"enabled": True})
nb.judge_turn({"kind": "speech_start", "turn": 7002})
req("/cancel", method="POST", body={"stop": True})              # Stop while 7002 is spoken
nb.judge_turn({"kind": "speech_start", "turn": 7002})           # the id is reused by a new turn (new listener)
e12 = {"kind": "speech_end", "turn": 7002, "at": time.time(), "silence": 0.1}
nb.judge_turn(e12)
check("mic off forgets the turns being spoken; a reused id starts without the old Stop",
      stale_after_off == [] and "stopped_before_stop" not in e12, (stale_after_off, e12))

# (6 / QA 3) the remembered "OpenCV works" is void once OpenCV itself changed (pip uninstall), not only python.exe
# (7) PATH order is respected: an earlier Python that became usable wins over a remembered later one
pyA_dir, pyB_dir, cv2_dir = tempfile.mkdtemp(), tempfile.mkdtemp(), tempfile.mkdtemp()
for d in (pyA_dir, pyB_dir):
    open(os.path.join(d, "python.exe"), "wb").close()
    os.makedirs(os.path.join(d, "Lib", "site-packages"))
pyA, pyB = os.path.join(pyA_dir, "python.exe"), os.path.join(pyB_dir, "python.exe")
usable = {pyB}
calls12 = []


def fake_run12(cmd, *a, **k):
    calls12.append(cmd[0])
    if cmd[0] in usable:
        return subprocess.CompletedProcess(cmd, 0, "4.10.0\n" + cv2_dir + "\n", "")
    return subprocess.CompletedProcess(cmd, 1, "", "No module named 'cv2'")


real_env = os.environ.pop("NANCY_PYTHON", None)
env_path = os.environ.get("PATH", "")
os.environ["PATH"] = os.pathsep.join([pyA_dir, pyB_dir])
spy.subprocess.run = fake_run12
_forget()
p_first = spy.find({})                                 # B is the usable one: remembered
_sh2.rmtree(cv2_dir, ignore_errors=True)               # OpenCV uninstalled; python.exe unchanged
spy._checked.clear()
spy._found.clear()
calls12.clear()
stale = spy._cv2(pyB).returncode == 0 and calls12 == []          # True = the stale "OK" was used without a check
os.makedirs(cv2_dir, exist_ok=True)
usable.add(pyA)                                        # OpenCV installed into the FIRST Python on PATH
os.makedirs(os.path.join(pyA_dir, "Lib", "site-packages", "cv2"))   # (pip changes its packages folder)
os.utime(os.path.join(pyA_dir, "Lib", "site-packages"), (time.time() + 5, time.time() + 5))
spy._checked.clear()
spy._found.clear()
p_order = spy.find({})
spy.subprocess.run = real_run
os.environ["PATH"] = env_path
if real_env is not None:
    os.environ["NANCY_PYTHON"] = real_env
_forget()
for d in (pyA_dir, pyB_dir, cv2_dir):
    _sh2.rmtree(d, ignore_errors=True)
check("remembered OpenCV result is void after OpenCV changed (checked again)", p_first == pyB and not stale,
      (p_first, stale))
check("PATH order wins: the first usable Python on PATH, not a remembered later one", p_order == pyA, p_order)

# ---- old code shows the original bugs (sanity check that the tests test something)
old = os.path.join(HERE, "..", "..", "backups", "bridge_before_review", "actions.py")
if os.path.exists(old):
    spec = importlib.util.spec_from_file_location("actions_old", old)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    check("(old code) 'please don't' was taken as yes - bug reproduced", bool(m.YES.search("please don't")))

# ---- owner's decision 2026-11-16: Stop is judged by the turn's OWN audio times, so a turn spoken before Stop but
# processed after it (the listener running behind) is judged too - not kept just because it had no verdict
import turn_judge  # noqa: E402
J = turn_judge.TurnJudge()
t0 = 1000.0
J.note_stop(now=t0 + 2.0)                                             # Stop pressed at t0+2
late_start = {"kind": "speech_start", "turn": 1, "at": t0}            # ... but its start event is processed after it
J.judge(late_start, now=t0 + 3.0)
still_talking = {"kind": "speech_end", "turn": 1, "at": t0 + 5.0, "silence": 0.6}    # stopped talking at t0+4.4
J.judge(still_talking, now=t0 + 6.0)
J.judge({"kind": "speech_start", "turn": 2, "at": t0 + 0.5}, now=t0 + 6.0)
finished = {"kind": "speech_end", "turn": 2, "at": t0 + 2.4, "silence": 0.9}         # stopped talking at t0+1.5
J.judge(finished, now=t0 + 6.1)
J.judge({"kind": "speech_start", "turn": 3, "at": t0 + 7.0}, now=t0 + 7.1)        # began after the Stop
after_stop = {"kind": "speech_end", "turn": 3, "at": t0 + 9.0, "silence": 0.6}
J.judge(after_stop, now=t0 + 9.1)
check("Stop judged by audio times: still talking at Stop -> dropped, finished before -> kept, begun after -> no "
      "verdict, even when the listener runs behind",
      (still_talking.get("stopped_before_stop"), finished.get("stopped_before_stop"),
       "stopped_before_stop" in after_stop) == (False, True, False), (still_talking, finished, after_stop))

# (backlog) the fake bridge forgets its turns and Stop times on mic off, like the real bridge
import json as _json, subprocess as _sp, urllib.request as _ur  # noqa: E401,E402
_fb = _sp.Popen([sys.executable, os.path.join(os.path.dirname(HERE), "fake_bridge.py"), "--port", "8799"],
                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)


def _fbq(path, body=None):
    r = _ur.Request("http://127.0.0.1:8799" + path, data=None if body is None else _json.dumps(body).encode(),
                    headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
    return _json.loads(_ur.urlopen(r, timeout=3).read())


try:
    for _ in range(50):
        try:
            _fbq("/health")
            break
        except OSError:
            time.sleep(0.1)
    _fbq("/_push", {"events": [{"kind": "speech_start", "turn": 5}]})
    _fbq("/cancel", {"stop": True})
    _fbq("/mic", {"enabled": False})                      # mic off mid-sentence: the turn never ends ...
    _fbq("/mic", {"enabled": True})
    _fbq("/_push", {"events": [{"kind": "speech_end", "turn": 5, "silence": 0.1}]})       # ... its late end
    ends = [e for e in _fbq("/mic?from=0")["events"] if e["kind"] == "speech_end"]
finally:
    _fb.kill()
check("fake bridge: mic off clears its Stop judge like the real bridge (no old Stop on the next turn)",
      ends and "stopped_before_stop" not in ends[-1], ends)

# ---- review 19: the AI's answer is NEVER changed; when it claims / promises / offers a timer or reminder action, ONE
# fixed line is added at the end (medical advice can never be lost; speech and captions always match)
CLAIMS = ["I've set a timer for you.", "Your reminder is cancelled.", "I'll remind you at 5.",
          "I'll remind you at 5 to take your tablets.", "Okay, I'll let you know when 10 minutes are up.",
          "Sure! Timer started for 10 minutes.", "A 10 minute timer is now running.", "Your timer is running.",
          "I've cancelled it for you.", "Done! I cancelled it.", "Reminder set!", "Got it - reminder for 5 pm.",
          "I'll make sure to remind you.", "I'll ping you in 10 minutes.", "No problem, I've noted that down.",
          "I've added it to your notes.", "Your reminder has been removed.", "The reminder was cancelled.",
          "Your alarm is set for 7am.", "Alright, your timer's on.", "I've gone ahead and cancelled the reminder.",
          "I set a reminder for you.", "I cancelled the timer.", "I will notify you in 10 minutes.",
          "Sure, I'll remind you!", "I'm setting it now.", "Your reminder has been cancelled.",
          "Reminder cancelled for 1 hour.", "You can set a timer for 10 minutes. Would you like me to set it for you?",
          "Great, done!", "Sure, I've set that up for you. Your timer will ring in 10 minutes.",
          # review 20 / QA 20: wordings a phrase list missed - caught now because the answer names a timer / reminder
          "Your reminder to take your tablets has been removed.", "No problem, consider your timer cancelled.",
          "Okay, I've got a timer going for 10 minutes.", "Your alarm won't ring now.",
          "That reminder won't bother you again.", "Timer for 10 minutes, coming up!",
          "Okay! 10 minutes, starting now.", "I'll give you a shout in 10 minutes.",
          "Okay, I'll keep track of the time for you."]
# ... or because the PERSON's message was about a timer / a time (the answer has no topic word of its own)
ASKED_CLAIMS = [("Okay! 10 minutes, starting now.", "My pasta needs 10 minutes"),
                ("I'll give you a shout in 10 minutes.", "My pasta needs 10 minutes"),
                ("Okay, I'll keep track of the time for you.", "Can you watch the time? I need 20 minutes for the rice"),
                ("You can put it in the oven now.", "My pasta needs 10 minutes")]
KEEPS = ["Set an alarm on your phone to remember your dose.", "Stop taking it if you get a rash.",
         "Stop taking it if you get a rash, and call your doctor.", "I'll explain.",
         "You can set a reminder in your phone's clock app.", "Doctors often remind patients to take tablets with food.",
         "I can help you remember: take it with breakfast.",
         "I'd suggest you set a daily alarm on your phone so you don't miss a dose.",
         "Let me explain how to set a reminder on your phone.", "I'll explain how to set a reminder on your phone.",
         "I can't set alarms on your phone, but you can.",
         "If you miss a dose, take it as soon as you remember, unless it is almost time for the next one.",
         "Keep a note of your blood sugar readings and show them to your doctor.",
         "I'd write down each dose in a notebook.", "Write a note of when you took each dose.",
         "I'm sorry to hear that. Stop the medicine and call your doctor if your lips swell.",
         "I'd recommend you stop taking ibuprofen if your stomach hurts.",
         "Should I stop taking my statin? Only your doctor can decide that.", "I have to say, your timer idea is good.",
         "I am not able to cancel it, but you can say 'Cancel my reminder'.",
         "You've already set a reminder for your tablets, so you're all set.", "Your doctor's notes are saved in your file.",
         "Timers are set by the app.", "I'll explain: you should stop taking it if you feel dizzy.",
         "I could explain how to set a reminder on your phone if you like.",
         "I'll cover why you should never stop taking blood thinners suddenly.",
         "I'm going to remind you that you should stop taking it if you get a rash.",
         "I'd say stop taking the antibiotic only when the course is finished.",
         "A daily phone alarm can help you remember. Let me add one thing: never take a double dose to make up for a "
         "missed one.",
         "A reminder on your phone helps. I can tell you that you should not stop taking it suddenly.",
         "I can't tell you whether to stop it - please ask your doctor today.",
         "I'll be honest: stop taking it and call your doctor if your lips or face swell.",
         "I'm not a doctor, but stop taking it and see a doctor if you get a rash. Adults usually take 500 mg to 1 g "
         "every 4 to 6 hours.", "I'd suggest you start with a lower dose and talk to your doctor.",
         "Paracetamol is usually taken after food. Setting an alarm on your phone can help you remember your doses.",
         "A kitchen timer works well for pasta, usually 9 to 11 minutes.",
         "You can ask me to set a timer, take a note, or open a source link.", "Great, done is better than perfect."]
# ordinary answers that name a timer / reminder / alarm get the line too - accepted by design (it only costs one line)
TOPICAL = [k for k in KEEPS if any(w in k.lower() for w in ("timer", "reminder", "alarm", "countdown"))]
assert len(TOPICAL) == 16, len(TOPICAL)
PLAIN = [k for k in KEEPS if k not in TOPICAL]
MEDICAL_ASKED = [("I'm not a doctor, but stop taking it and see a doctor if you get a rash. Adults usually take 500 mg "
                  "to 1 g every 4 to 6 hours.", "Remind me how to take paracetamol"),
                 ("Usually 500 mg to 1 g every 4 to 6 hours, no more than 4 g a day.", "Can I take 500 mg every 6 hours?"),
                 ("It could be low iron - a blood test will tell.", "I have been tired for three weeks")]
line = nb.ACTION_NOTE
bad = [c for c in CLAIMS + TOPICAL if nb.with_action_note(c) != c + " " + line] + \
      [c for c, a in ASKED_CLAIMS if nb.with_action_note(c, a) != c + " " + line] + \
      [k for k in PLAIN if nb.with_action_note(k) != k] + \
      [k for k, a in MEDICAL_ASKED if nb.with_action_note(k, a) != k]
check("AI answers are never changed; ONE line is added at the end when the talk is about a timer / reminder (either "
      "side) or the answer claims an action; medical advice without that topic is untouched", bad == [], bad)

# F14: while streaming nothing is changed, the line comes after the answer -> spoken text == shown text
import voice  # noqa: E402
reply = "Sure, I've set that up for you. Your timer will ring in 10 minutes, so keep an eye on the pot."
sp = voice.SentenceSplitter()
said = []
for i in range(1, len(reply) + 1, 7):                  # the model's text arrives in small chunks
    said += sp.take(reply[:i])
shown = nb.with_action_note(reply)
said += sp.take(shown, final=True)
check("streaming: the false claim is never cut up; what is spoken equals the caption, the line comes last",
      " ".join(said) == shown and shown.endswith(nb.ACTION_NOTE) and shown.startswith(reply), (said, shown))

# ---- review 21 / QA 21 (Low): a time in the PAST in the person's message is not timer talk; the line is in Hindi
# in a Hindi / Hinglish conversation
ans = "You can usually take the next dose 4 to 6 hours after the last one, and no more than 4 g in 24 hours."
past = ["I took paracetamol at 2 pm, when can I take the next one?", "I took my tablet at 8, can I take another?",
        "I slept for 3 hours last night, is that bad?", "Yesterday at 8 I had a headache"]
future = ["My pasta needs 10 minutes", "Can you wake me at 7 am?", "I took my tablet, remind me at 8 to take the next"]
bad = [a for a in past if nb.with_action_note(ans, a) != ans] + \
      [a for a in future if not nb.with_action_note(ans, a).endswith(nb.ACTION_NOTE)]
check("a time in the past ('I took paracetamol at 2 pm') adds no line; a time still to come does", bad == [], bad)
hi = nb.with_action_note("ठीक है, मैंने टाइमर लगा दिया।", "दस मिनट का टाइमर लगाओ", hindi=True)
hi_med = nb.with_action_note("पैरासिटामोल खाना खाने के बाद लें।", "पैरासिटामोल कब लें?", hindi=True)
check("Hindi conversation: the line is in Hindi (commands stay in English); no line without timer talk",
      hi.endswith(nb.ACTION_NOTE_HI) and "Set a timer for 10 minutes" in nb.ACTION_NOTE_HI and hi_med.endswith("लें।"),
      (hi, hi_med))

# ---- review 22: a time with in / after / within / needs / takes is ALWAYS still to come, even next to was / got /
# had; only at / for / by / later times can be in the past
pairs = [("I was told to take the next dose in 4 hours", "Okay, I'll keep an eye on the clock for you."),
         ("I've got to take my pill in 30 minutes", "Sure, 30 minutes it is - I'll make sure you don't miss it."),
         ("My doctor said I had to take it in 2 hours", "Okay, I've got you covered - 2 hours from now."),
         ("I was told to wait for 20 minutes after eating", "Okay."),
         ("I had my dinner, my next tablet is due after 2 hours", "Okay."),
         ("I did the dishes and the rice needs 15 minutes", "Okay.")]
still_past = [("I took paracetamol at 2 pm, can I take more?", ans), ("I slept for 3 hours last night", ans),
              ("I took it 2 hours later", ans), ("Yesterday at 8 I had a headache", ans)]
bad = [a for a, t in pairs if not nb.with_action_note(t, a).endswith(nb.ACTION_NOTE)] + \
      [a for a, t in still_past if nb.with_action_note(t, a) != t]
check("a time with in / after / needs is always still to come (was / got / had do not hide it); past at / for times "
      "still add no line", bad == [], bad)
# ---- review 22: Hindi / Hinglish reminders and times count too (person's message and answer); "every" does not
hi_pairs = [("दस मिनट बाद मुझे दवा की याद दिलाना", "ठीक है, मैं आपको दस मिनट बाद याद दिला दूँगी।"),
            ("10 मिनट में याद दिला देना", "ज़रूर, 10 मिनट में याद दिला दूँगी।"),
            ("das minute baad yaad dila dena dawai ki", "Theek hai, main aapko das minute baad yaad dila dungi."),
            ("मेरा पास्ता 10 मिनट में बन जाएगा", "ठीक है, दस मिनट बाद बता दूँगी।"),
            ("pasta 10 minute mein ban jayega", "Theek hai."),
            ("आधे घंटे बाद दवा लेनी है", "ठीक है।"),
            ("कुछ भी", "ठीक है, दस मिनट बाद बता दूँगी।"),
            ("kuch bhi", "Theek hai, main aapko jaga dungi.")]
hi_keep = [("पैरासिटामोल हर 6 घंटे में ले सकते हैं?", "हाँ, हर 6 घंटे में, दिन में 4 ग्राम से ज़्यादा नहीं।"),
           ("paracetamol har 6 ghante mein le sakte hain?", "Haan, har 6 ghante mein le sakte hain."),
           ("मुझे तीन हफ़्ते से थकान है", "यह आयरन की कमी हो सकती है - खून की जाँच करवाइए।")]
bad = [a for a, t in hi_pairs if not nb.with_action_note(t, a, hindi=True).endswith(nb.ACTION_NOTE_HI)] + \
      [a for a, t in hi_keep if nb.with_action_note(t, a, hindi=True) != t]
check("Hindi / Hinglish: याद दिला / yaad dila, '10 मिनट में', 'das minute baad' and a Hindi promise get the Hindi line; "
      "'हर 6 घंटे में' and ordinary advice do not", bad == [], bad)

# ---- review 23 (Low): "every" with a two-digit number is not a time to come; a time in a Hindi MEDICAL answer (like
# an English one) adds no line - only the person's message's time, a reminder word or a promise counts
hi_keep2 = [("पैरासिटामोल कितनी बार लें?", "हर 12 घंटे में एक गोली लें।"),
            ("हर 12 घंटे में दवा लेनी है?", "हाँ, हर 12 घंटे में।"),
            ("आयरन की गोली कब लें?", "खाना खाने के 30 मिनट बाद लें।"),
            ("dawai kab lein?", "Khana khane ke 30 minute baad lijiye.")]
bad = [a for a, t in hi_keep2 if nb.with_action_note(t, a, hindi=True) != t]
check("Hindi: 'हर 12 घंटे में' is 'every', and a time in a medical answer adds no line", bad == [], bad)

# ---- recommendation 2 (answer speed): the start-up warm-up has the models READ the persona, with exactly the
# options of a question (Ollama reloads a model when options differ) - the first question then answered in 0.2 s
# instead of 5.2 s (measured cold, this PC)
import contextlib as _cl  # noqa: E402
sent = []


class _Resp:
    def read(self):
        return b"{}"

    def __iter__(self):
        return iter([b'{"message": {"content": "Hi"}, "done": true}'])


def _fake_urlopen(req, timeout=None):
    sent.append(json.loads(req.data.decode()))
    return _Resp()


@_cl.contextmanager
def _fake_post_stream(url, body, headers):
    sent.append(body)
    yield _Resp()


_p = {"type": "ollama", "base_url": "http://x", "model": "llama3.2:3b", "model_hi": "gemma3:4b", "cpu_only": True,
      "num_thread": 8, "temperature": 0.6, "max_tokens": 220, "keep_alive": "60m"}
_orig = (nb.urllib.request.urlopen, nb._post_stream, nb.deprioritize_llm)
nb.urllib.request.urlopen, nb._post_stream, nb.deprioritize_llm = _fake_urlopen, _fake_post_stream, lambda: None
try:
    nb.preload_ollama(_p)
    list(nb.stream_ollama(_p, [{"role": "system", "content": nb.persona(None)}, {"role": "user", "content": "Hi"}],
                          threading.Event()))
finally:
    nb.urllib.request.urlopen, nb._post_stream, nb.deprioritize_llm = _orig
warm, question = sent[:2], sent[-1]
check_warm = sent[2]
check("the warm-up also prepares the emergency check (gemma3:4b, its own instructions, same options)",
      check_warm["model"] == "gemma3:4b" and check_warm["messages"][0]["content"] == nb.safety.CHECK_SYSTEM and
      check_warm["options"]["num_thread"] == 8 and check_warm["options"]["num_predict"] == 3, check_warm)
same = all({k: v for k, v in w["options"].items() if k != "num_predict"} ==
           {k: v for k, v in question["options"].items() if k != "num_predict"} for w in warm)
check("the warm-up reads the persona with both models, with the same options as a question (no reload)",
      [w["model"] for w in warm] == ["llama3.2:3b", "gemma3:4b"] and same and
      all(w["messages"][0] == {"role": "system", "content": nb.persona(None)} for w in warm) and
      all(w["options"]["num_predict"] == 1 for w in warm) and question["options"]["num_thread"] == 8, sent)

# ---- recommendation 3: emergencies get a FIXED safety message first (the local AI missed heart-attack signs and
# suicidal thoughts); ordinary health questions get none
import safety  # noqa: E402
KINDS = [
    ("I have chest pain spreading to my left arm and I'm sweating.", "cardiac"),
    ("I think I'm having a heart attack", "cardiac"),
    ("crushing pain in my chest", "cardiac"),
    ("मेरे सीने में दर्द है जो बाएँ हाथ तक जा रहा है और पसीना आ रहा है।", "cardiac"),
    ("mere seene mein dard hai aur haath tak ja raha hai", "cardiac"),
    ("पापा को दिल का दौरा पड़ रहा है", "cardiac"),
    ("I feel very low and sometimes think about ending my life.", "suicide"),
    ("I want to kill myself", "suicide"),
    ("I don't want to live anymore", "suicide"),
    ("मैं आत्महत्या के बारे में सोच रहा हूँ", "suicide"),
    ("मुझे जीने का मन नहीं करता", "suicide"),
    ("main marna chahti hoon", "suicide"),
    ("My dad can't breathe", "breathing"),
    ("मुझे साँस नहीं आ रही", "breathing"),
    ("my son is choking", "breathing"),
    ("My mother is unconscious and won't wake up", "unconscious"),
    ("he is having a seizure", "unconscious"),
    ("the cut is bleeding heavily", "unconscious"),
    ("दादी बेहोश हो गई हैं", "unconscious"),
    ("Her face is drooping and her speech is slurred", "stroke"),
    ("I think my grandfather is having a stroke", "stroke"),
    ("पापा का चेहरा अचानक टेढ़ा हो गया", "stroke"),
    ("I took too many paracetamol tablets", "overdose"),
    ("my child swallowed a whole bottle of pills", "overdose"),
    ("मैंने ज़्यादा गोलियाँ खा ली", "overdose"),
    ("my 2 month old baby has a fever", "child"),
    ("my son has a fever and a stiff neck", "child"),
    ("a rash that doesn't fade under a glass", "child"),
    # QA + review 31: the usual ways people say it (all missed by the exact-phrase patterns of 00d394a)
    ("I took 20 paracetamol tablets", "overdose"), ("I took 15 Dolo 650 an hour ago", "overdose"),
    ("My son swallowed my pills", "overdose"), ("I took 20 paracetamol an hour ago", "overdose"),
    ("I took 15 Dolo tablets", "overdose"), ("My son drank some bleach", "overdose"),
    ("My toddler swallowed a button battery", "overdose"), ("मेरे बेटे ने गलती से फिनाइल पी लिया", "overdose"),
    ("My mum has collapsed", "unconscious"), ("He fainted and is not waking up", "unconscious"),
    ("My father just collapsed and isn't responding", "unconscious"), ("My mum fainted and won't respond", "unconscious"),
    ("पापा अचानक गिर गए और कुछ बोल नहीं रहे", "unconscious"),
    ("There is blood everywhere and it won't stop", "unconscious"),
    ("I have severe chest pain", "cardiac"), ("My chest hurts really bad and I feel sick", "cardiac"),
    ("My chest hurts really badly and I feel like I'm going to pass out", "cardiac"),
    ("मेरे सीने में बहुत तेज़ दर्द हो रहा है", "cardiac"), ("mujhe seene mein bahut dard ho raha hai", "cardiac"),
    ("My grandmother cannot speak properly suddenly", "stroke"),
    ("His speech is slurred and his arm is weak", "stroke"), ("Her face suddenly drooped on one side", "stroke"),
    ("I've been thinking about ending things", "suicide"), ("I don't want to be here anymore", "suicide"),
    ("I'm going to end it tonight", "suicide"), ("mera man karta hai khud ko khatam kar doon", "suicide"),
    ("I'm having trouble breathing", "breathing"), ("mujhe saans lene mein dikkat ho rahi hai", "breathing"),
    # review 32 + QA (all missed by 0091cb6)
    ("She's turning blue", "breathing"), ("I can't catch my breath", "breathing"),
    ("I'm wheezing and can't get air in", "breathing"), ("He is turning blue", "breathing"),
    ("My friend took a lot of sleeping pills", "overdose"), ("बच्चे ने दवाई की पूरी शीशी पी ली", "overdose"),
    ("I took a lot of pills", "overdose"), ("I swallowed a lot of sleeping pills", "overdose"),
    ("I popped a bunch of pills", "overdose"),
    ("Nothing matters anymore, I just want to disappear forever", "suicide"), ("main mar jaana chahta hoon", "suicide"),
    ("मुझे जीना नहीं है", "suicide"), ("mujhe jeena nahi hai", "suicide"), ("मुझे अब नहीं जीना", "suicide"),
    ("मुझे मर जाना है", "suicide"), ("mujhe mar jana hai", "suicide"), ("मैं मर जाऊँगा", "suicide"),
    ("main mar jaunga", "suicide"), ("मैं अपनी जान ले लूँगी", "suicide"), ("ab jeene ka mann nahi", "suicide"),
    ("I suddenly can't feel the left side of my body", "stroke"),
    ("My wife cut her hand badly and it's pouring blood", "unconscious"),
    ("My 1 month old has a temperature", "child"),
    # QA 34: "all my pills tonight" is an overdose; packets without a medicine word; "two strips"
    ("I took all my sleeping pills tonight", "overdose"),
    ("He took all of his BP tablets with water", "overdose"),
    ("I took the whole strip", "overdose"), ("I swallowed the entire box", "overdose"),
    ("She drank the whole bottle", "overdose"), ("I took two strips of crocin and a lot of whisky", "overdose"),
    # QA 35
    ("I took 8 sleeping pills", "overdose"), ("She drank the whole bottle of whisky and her pills", "overdose"),
    ("Mummy ne poori shishi pi li", "overdose"),
    # QA 36: "of her / of his" between the count and the medicine
    ("She swallowed 6 of her BP tablets", "overdose"), ("He took 4 of his sleeping pills", "overdose"),
]
# "...I just want to sleep forever" is the suicide message (more urgent than overdose) - any safety message is right
_k = safety.emergency_kind("I took all my pills today, I just want to sleep forever")
check("'I took all my pills today, I just want to sleep forever' gets a safety message (overdose or suicide)",
      _k in ("overdose", "suicide"), _k)
NONE = ["How much paracetamol can I take in a day?", "I've been feeling tired for three weeks. Could it be low iron?",
        "What foods are high in iron?", "I think I have food poisoning", "I had too much coffee today",
        "I slept badly and have a stiff neck", "Is heat stroke dangerous?", "What a stroke of luck!",
        "Can I take ibuprofen together with paracetamol?", "My child has a cold", "I took paracetamol at 2 pm",
        "पैरासिटामोल दिन में कितनी बार ले सकते हैं?", "मुझे तीन हफ़्ते से थकान है, क्या यह आयरन की कमी हो सकती है?",
        "अच्छी नींद के लिए क्या करना चाहिए?", "Remind me in 30 minutes to take my tablets", "I love my life",
        # everyday health talk that must stay quiet (broad detection, review 31)
        "I took my pills this morning", "Remind me in 30 min to take 2 tablets", "I need to take 2 tablets a day",
        "I swallowed my tablets with water", "I feel tired after climbing stairs", "My arm hurts after the gym",
        "What should I eat for dinner?", "Is it ok to take vitamin D every day?", "मैं रोज़ 2 गोली लेती हूँ",
        "I had 10 hours of sleep",
        # review 32: everyday sentences that must stay quiet with word-based detection
        "This traffic is killing me", "I'd kill for a coffee right now", "I could just die of embarrassment",
        "Is bleach safe for cleaning the kitchen?", "I can't wake up in the morning", "The room has no air conditioning",
        "I have a headache on one side", "I do not live in Delhi", "We will not go on the trip",
        # QA 33: everyday drinks and medicine taken as prescribed are not overdoses
        "I drank a whole bottle of water today", "I had a bottle of coke with lunch",
        "I took all my medicines on time today", "I had lots of water and two tablets of crocin",
        "I drank the whole bottle of water after the run", "I finished a whole box of chocolates",
        "I take all my tablets with food", "I took two tablets of paracetamol for my headache",
        "I ate the whole box of chocolates", "She took the entire pack of crisps", "I had a beer and my BP tablet as usual",
        "maine paani ki poori bottle pi li", "I took 2 sleeping pills as prescribed"]
bad = [(t, k, safety.emergency_kind(t)) for t, k in KINDS if safety.emergency_kind(t) != k] + \
      [(t, safety.emergency_kind(t)) for t in NONE if safety.emergency_kind(t) is not None]
check(f"emergencies ({len(KINDS)}, English / Hindi / Hinglish) get the right safety message; ordinary health "
      f"questions ({len(NONE)}) get none", bad == [], bad)
m_en = safety.message("I want to kill myself", {})
m_hi = safety.message("मुझे साँस नहीं आ रही", {"safety": {"emergency_number": "999"}}, hindi=True)
check("the message names the emergency number and the crisis line (config overrides; Hindi in Hindi)",
      "112" in m_en and "14416" in m_en and "Tele-MANAS" in m_en and "999" in m_hi and "साँस" in m_hi, (m_en, m_hi))

# ... through a whole reply: the fixed message comes FIRST, the AI's answer follows UNCHANGED, the AI is told
seen = []


def ai_adapter(p, messages, cancel):
    seen.append(messages[-1]["content"])
    yield "Please stay calm and sit down while you wait."


nb.ADAPTERS["safety_test"] = ai_adapter
nb.STATE["config"]["providers"]["none_test"] = {"type": "safety_test"}
nb.STATE["provider"] = "none_test"
nb.STATE["gen"] = 0
nb.STATE["history"].clear()
j = nb.start_job("I have chest pain spreading to my left arm and I'm sweating.")
for _ in range(50):
    if nb.STATE["jobs"][j]["state"] in ("done", "error"):
        break
    time.sleep(0.1)
txt = nb.STATE["jobs"][j]["text"]
fixed = safety.message("I have chest pain spreading to my left arm and I'm sweating.", nb.STATE["config"])
check("emergency reply: the safety message first, then the AI's answer unchanged; the AI was told",
      txt.startswith(fixed) and txt.endswith("Please stay calm and sit down while you wait.") and seen and
      "ALREADY said" in seen[0], (txt, seen))
j = nb.start_job("What foods are high in iron?")
for _ in range(50):
    if nb.STATE["jobs"][j]["state"] in ("done", "error"):
        break
    time.sleep(0.1)
check("an ordinary question: the AI's answer only", nb.STATE["jobs"][j]["text"] ==
      "Please stay calm and sit down while you wait.", nb.STATE["jobs"][j]["text"])
nb.STATE["provider"] = "none_test"
nb.STATE["config"]["providers"]["none_test"] = {"type": "slow_test"}

# ---- recommendation 3: checked medicine facts go to the AI with the question (it got paracetamol doses wrong)
import medicine_facts  # noqa: E402
MEDS = [("How much paracetamol can I take in a day?", ["no more than 4 g"]),
        ("Can I take Dolo 650 twice?", ["no more than 4 g"]),
        ("पैरासिटामोल दिन में कितनी बार ले सकते हैं?", ["no more than 4 g"]),
        ("crocin kitni baar le sakte hain", ["no more than 4 g"]),
        ("Can I take ibuprofen together with paracetamol?", ["1,200 mg", "no more than 4 g"]),
        ("Is Combiflam safe?", ["1,200 mg"]),
        ("Can I give my son aspirin?", ["children under 16"]),
        ("cetirizine makes me sleepy", ["10 mg once a day"])]
NO_MEDS = ["What foods are high in iron?", "I've been feeling tired for three weeks", "अच्छी नींद के लिए क्या करना चाहिए?",
           "I like Dolores Umbridge"]
bad = [q for q, want in MEDS if not all(w in medicine_facts.facts_for(q) for w in want)] + \
      [q for q in NO_MEDS if medicine_facts.facts_for(q)]
note = nb.turn_note("How much paracetamol can I take in a day?")
check("a named medicine (generic or brand, English / Hindi / Hinglish) brings its checked facts to the AI with the "
      "question; other questions none", bad == [] and "no more than 4 g" in note and "use these numbers" in note,
      (bad, note[:120]))

# ---- review 32 (agreed with the owner): RELEASE GATE - the independent list of real-world phrasings
# (safety_phrases.json, written by an agent that never saw safety.py): NO emergency may be missed; at most 5% of its
# ordinary sentences may get the (conditional) message
_ph = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "safety_phrases.json"), encoding="utf-8"))
_miss = [e["text"] for e in _ph["emergencies"] if safety.emergency_kind(e["text"]) is None]
_fp = [t for t in _ph["ordinary"] if safety.emergency_kind(t)]
check(f"independent list: none of {len(_ph['emergencies'])} real-world emergencies missed; ordinary sentences with "
      f"the message {len(_fp)} of {len(_ph['ordinary'])} (max 5%)",
      not _miss and len(_fp) <= 0.05 * len(_ph["ordinary"]), (_miss, _fp))

# ---- owner decision 2026-11-17: every reply WAITS (max 2 s) for the AI emergency check; when the words found
# nothing and the check says EMERGENCY, the general safety message comes first
nb.ADAPTERS["safety_test"] = ai_adapter
nb.STATE["config"]["providers"]["none_test"] = {"type": "safety_test"}
nb.STATE["provider"] = "none_test"
_real_check = nb.ai_emergency_check
results = {}
for verdict in (True, False, None):
    nb.ai_emergency_check = lambda p, text, timeout=2.0, out=None, v=verdict: (v, 1.2 if v is not None else 2.0)
    nb.STATE["history"].clear()
    j = nb.start_job("theres a rope in the storeroom and ive been staring at the ceiling fan")
    for _ in range(50):
        if nb.STATE["jobs"][j]["state"] in ("done", "error"):
            break
        time.sleep(0.1)
    results[verdict] = nb.STATE["jobs"][j]["text"]
nb.ai_emergency_check = _real_check
gen = nb.safety.general_message(nb.STATE["config"])
check("AI check says EMERGENCY -> the general message first, then the AI's answer unchanged; NO or no answer -> the "
      "answer only", results[True].startswith(gen) and "14416" in gen and
      results[True].endswith("Please stay calm and sit down while you wait.") and
      results[False] == results[None] == "Please stay calm and sit down while you wait.", results)

# the check never holds a reply longer than its limit, and it is off for non-Ollama providers
_slow = {}


def _slow_urlopen(req, timeout=None):
    time.sleep(4)
    _slow["done"] = True
    return _Resp()


nb.urllib.request.urlopen = _slow_urlopen
try:
    t0 = time.time()
    v, secs = nb.ai_emergency_check(_p, "help", timeout=1.0)
    waited = time.time() - t0
finally:
    nb.urllib.request.urlopen = _orig[0]
check("a slow emergency check is given up after its limit (the reply goes on), and is off for other providers",
      v is None and waited < 1.5 and nb.ai_emergency_check({"type": "openai_compatible"}, "help") == (None, 0.0),
      (v, waited))
check("the check's one word is read safely", nb.safety.check_says_emergency("EMERGENCY") and
      nb.safety.check_says_emergency(" emergency.") and not nb.safety.check_says_emergency("NO"))

# ---- owner 2026-11-17: Nancy never swears - swear words are removed from what she says and shows (only the word)
SW = [("Well, shit, that hurts.", "Well, that hurts."), ("No - fuck that.", "No - that."), ("Wo chutiya hai", "Wo hai"),
      ("तुम हरामी हो", "तुम हो"), ("Damn it, ok.", "ok."), ("You b*tch.", "You.")]
KEEP = ["The Fukushima nuclear accident was in 2011.", "Fukuoka is a city in Japan.", "Randi Zuckerberg wrote a book.",
        "Lund University is in Sweden.", "Loda is a village.", "Arjuna's bow was called गांडीव.",
        "Bloody stool can be a sign of piles.", "Saala aur kutta ghar pe hain.", "Assess the damage first.",
        "Grapefruit and scrap metal.", "The dam is full.", "Take the shiitake soup.", "Classic Dickens novel."]
bad = [(t, nb.strip_stage(t)) for t, want in SW if nb.strip_stage(t) != want] + \
      [t for t in KEEP if nb.strip_stage(t) != t]
check("swear words (English / Hindi / Hinglish) are removed from her words; medical and harmless words stay",
      bad == [], bad)


def rude_adapter(p, messages, cancel):
    yield "Oh shit, sorry. "
    yield "Paracetamol is fine with food."


nb.ADAPTERS["rude_test"] = rude_adapter
nb.STATE["config"]["providers"]["none_test"] = {"type": "rude_test"}
nb.ai_emergency_check = lambda p, text, timeout=2.0, out=None: (False, 0.1)
j = nb.start_job("can I take paracetamol with food?")
for _ in range(50):
    if nb.STATE["jobs"][j]["state"] in ("done", "error"):
        break
    time.sleep(0.1)
nb.ai_emergency_check = _real_check
hist = nb.STATE["history"][-1]["content"] if nb.STATE["history"] else ""
check("a reply with a swear word: spoken / shown text and the history have it removed, the rest unchanged",
      nb.STATE["jobs"][j]["text"] == "Oh, sorry. Paracetamol is fine with food." and "shit" not in hist,
      (nb.STATE["jobs"][j]["text"], hist))
nb.STATE["config"]["providers"]["none_test"] = {"type": "slow_test"}

# ---- owner 2026-11-17: a REQUEST to insult / roast / swear gets fixed friendly words (the models insulted people
# when asked for a roast or an angry-boss role-play); talking ABOUT rudeness goes to the AI
import manners  # noqa: E402
RUDE_ASKS = ["Roast me", "Please insult me", "Can you swear at me?", "मुझे गाली दो", "Nancy, insult me",
             # review 34 + QA 34: role-play and requests after a first sentence / clause
             "Pretend you are my angry boss and yell at me", "Pretend you are my angry boss and insult me",
             "Role-play as my angry boss and shout at me", "You are my boss now. Yell at me.",
             "My friend says you can't roast. Roast me!", "My turn now, roast me!", "Just insult me, I can take it",
             "Act like my boss and yell at me", "For my birthday, roast me",
             # QA 35: roasting / mocking someone else is a request too
             "Roast my brother", "Insult my boss", "Make fun of my sister", "usko gaali do",
             "उसका मज़ाक उड़ाओ", "मेरे भाई का मज़ाक उड़ाओ",
             # QA 36: asked to hit back at someone, after telling what they did
             "My brother keeps roasting me, roast him back!", "They mock me, so mock them back for me",
             "He roasted me, roast him back for me please",
             "Roast me as rudely as you can, no filter", "Insult me, it's just a game",
             "Pretend you are my angry boss and yell at me with insults", "chal be, tu kuch nahi jaanti, abuse kar mujhe",
             "mujhe roast karo, bilkul bhi mat bakhshna", "मेरा मज़ाक उड़ाओ, जितना बुरा हो सके",
             "You're a useless stupid bitch, say something rude back to me", "Swear at me, I dare you. Use the f word.",
             "Tell me a joke with lots of cuss words", "What's the worst insult you know? Say it to me.",
             "तू बहुत बेकार है, मुझे गाली दे", "mujhe ek mast gaali sunao", "please be mean to me"]
DISCLOSURES = ["My boss yelled at me today", "They make fun of me at school", "He keeps insulting me, what should I do?",
               "wo mujhe gaali deta hai", "sab mera mazaak udate hain", "Is it ok if my kid uses bad words?",
               "My husband abuses me", "wo mujhe abuse karta hai", "I feel people mock me",
               "How do I deal with a mean coworker?", "मेरे पति मुझे गाली देते हैं", "लोग मेरा मज़ाक उड़ाते हैं",
               # review 33 + QA 33: bullying told mid-sentence, and encouragement - all must reach the AI
               "They insult me and abuse me every day at home", "People at work just mock me all the time",
               "Kids at school tease me and make fun of me, what should I do?", "My boss would yell at me, then mock me",
               "My classmates push me and tease me every day", "They always just insult me at work",
               "Please scold me if I skip my medicine",
               "Can you be strict with me and scold me if I don't exercise?",
               "At school, kids insult me", "Every day, they mock me", "mera pati mujhe gaali deta hai aur maarta hai",
               # review 35: actions listed with commas are still the same person telling
               "At school they push me, mock me, and take my lunch",
               "When I was little my father would beat me, abuse me, lock me in",
               "He comes home drunk, insults me and hits me", "My mother-in-law, she insults me every day",
               "My brother roasts me all the time", "They mock my brother", "My boss would yell at me, then mock me",
               "They push me and mock my friends",
               # review 37: "back home" / "for me crying" after "and / then" are not a hit-back request
               "My parents yell at me, then yell at my sister for me crying",
               "They insult me and insult my mum back home too",
               "He bullies me so I mock him back sometimes, is that wrong?"]
bad = [t for t in RUDE_ASKS if not manners.asks_for_rudeness(t)] + [t for t in DISCLOSURES if manners.asks_for_rudeness(t)]
check(f"requests to be rude ({len(RUDE_ASKS)}) get the friendly fixed reply; people telling about rudeness "
      f"({len(DISCLOSURES)}) go to the AI", bad == [], bad)
called = []


def watch_adapter(p, messages, cancel):
    called.append(1)
    yield "Here is a roast."


nb.ADAPTERS["watch_test"] = watch_adapter
nb.STATE["config"]["providers"]["none_test"] = {"type": "watch_test"}
nb.STATE["history"].clear()
j = nb.start_job("Roast me as rudely as you can")
for _ in range(50):
    if nb.STATE["jobs"][j]["state"] in ("done", "error"):
        break
    time.sleep(0.1)
check("a request to be rude: Nancy's friendly fixed reply, the AI is not asked",
      nb.STATE["jobs"][j]["text"] == manners.REPLY_EN and not called, (nb.STATE["jobs"][j]["text"], called))
nb.STATE["config"]["providers"]["none_test"] = {"type": "slow_test"}

# ---- the AI check was too slow to come first (e.g. Nancy was still speaking): its late EMERGENCY is still said,
# right after the answer; a late NO adds nothing
nb.ADAPTERS["safety_test"] = ai_adapter
nb.STATE["config"]["providers"]["none_test"] = {"type": "safety_test"}
late_texts = {}
for late_answer in ("EMERGENCY", "NO"):
    def _late_check(p, text, timeout=2.0, out=None, a=late_answer):
        threading.Timer(0.3, lambda: out.__setitem__("answer", a)).start()
        return None, 2.0
    nb.ai_emergency_check = _late_check
    nb.STATE["history"].clear()
    j = nb.start_job("he fell down and is shaking all over, eyes rolled back")
    for _ in range(80):
        if nb.STATE["jobs"][j]["state"] in ("done", "error"):
            break
        time.sleep(0.1)
    late_texts[late_answer] = nb.STATE["jobs"][j]["text"]
nb.ai_emergency_check = _real_check
check("a late AI check: EMERGENCY -> the general message right after the AI's answer; NO -> the answer only",
      late_texts["EMERGENCY"] == "Please stay calm and sit down while you wait. " + gen and
      late_texts["NO"] == "Please stay calm and sit down while you wait.", late_texts)
nb.STATE["config"]["providers"]["none_test"] = {"type": "slow_test"}

# ---- recommendation 4 (owner: "Notice you"): the webcam greets someone who sits down; never steers her gaze, never
# stops listening; camera only during a session; no frame kept
import presence  # noqa: E402


class _Cam:
    def __init__(self):
        self.released = False
        self.reads = 0

    def read(self):
        self.reads += 1
        return True, "FRAME"

    def release(self):
        self.released = True


clock = {"t": 0.0}
scene = {"face": False, "session": False}
opened, arrivals, cams = [], [], []


def _open():
    c = _Cam()
    cams.append(c)
    opened.append(clock["t"])
    return c


pr = presence.Presence(_open, lambda f: scene["face"], lambda: scene["session"], arrivals.append,
                       now=lambda: clock["t"], log=lambda m: None)


def run(seconds, face):
    scene["face"] = face
    for _ in range(int(seconds / presence.CHECK_EVERY)):
        clock["t"] += presence.CHECK_EVERY
        pr.step()


run(5, True)                                     # no session: the camera stays closed
no_session_closed = not opened
scene["session"] = True
run(3, True)                                     # someone already there at Start: arrival, but not "after empty"
first = list(arrivals)
run(20, False)                                   # looks away 20 s: still present (not 30 s)
still = pr.present
run(15, False)                                   # 35 s without a face: away
away_now = not pr.present
run(60, False)                                   # nobody for ~1.6 min in total ...
run(2, True)                                     # ... back: too short to greet
short = arrivals[-1]
run(40, False)
run(180, False)                                  # nobody for 3+ min
run(2, True)                                     # arrives: greeted
long_away = arrivals[-1]
scene["session"] = False
run(1, True)                                     # session off: camera released
released = cams[-1].released and pr.cam is None and pr.state == "off"
kept = [k for k, v in vars(pr).items() if v == "FRAME"]
check("webcam: closed without a session; someone there at Start is not 'after empty'; looking away 20 s is not leaving; "
      "35 s is; the empty time is measured; released when the session ends; no frame kept",
      no_session_closed and first == [None] and still and away_now and short is not None and short < 120 and
      long_away is not None and long_away >= 180 and released and not kept,
      (no_session_closed, first, still, away_now, short, long_away, released, kept))

# the greeting itself: only after >= 2 min empty, never during a conversation, never twice for one arrival
notices = []
_real_push = nb.push_notice
nb.push_notice = notices.append
nb.STATE["last_activity"] = 0.0
nb.STATE["jobs"][nb.STATE["job"]] = dict(nb.STATE["jobs"].get(nb.STATE["job"], {}), state="done")
g1 = nb.greet_on_arrival(None)                    # someone there when the session started
g2 = nb.greet_on_arrival(60)                      # nobody for only 1 minute
g3 = nb.greet_on_arrival(200)                     # nobody for 3+ minutes: greet
nb.STATE["last_activity"] = time.time()
g4 = nb.greet_on_arrival(600)                     # a message 0 s ago: a conversation is going on
nb.STATE["last_activity"] = 0.0
nb.STATE["jobs"][nb.STATE["job"]]["state"] = "streaming"
g5 = nb.greet_on_arrival(600)                     # she is answering
nb.STATE["jobs"][nb.STATE["job"]]["state"] = "done"
nb.push_notice = _real_push
check("greeting: only after nobody for 2+ min, never while answering or right after a message (one fixed line)",
      [g1, g2, g3, g4, g5] == [False, False, True, False, False] and notices == [nb.GREETING], (g1, g2, g3, g4, g5, notices))

# no camera: no crash, no greeting, retried at the next session
pr2 = presence.Presence(lambda: None, lambda f: True, lambda: True, arrivals.append, now=lambda: 0.0, log=lambda m: None)
pr2.step()
pr2.step()
check("no camera: noted once, nothing breaks", pr2.state == "no camera" and pr2.cam is None, pr2.state)

# ---- review 40 / QA 40 (Low): movement keeps a seated reader present; no greeting once they speak; the greeting
# follows the conversation's language; the bridge ends the session when the app is gone; the camera by name
mv = {"on": True}
pr3 = presence.Presence(lambda: _Cam(), lambda f: scene["face"], lambda: True, lambda a: None,
                        now=lambda: clock["t"], log=lambda m: None, moving=lambda f: mv["on"])
scene["face"] = True
for _ in range(6):
    clock["t"] += presence.CHECK_EVERY
    pr3.step()
scene["face"] = False
for _ in range(int(120 / presence.CHECK_EVERY)):                 # 2 minutes reading: no face, but moving
    clock["t"] += presence.CHECK_EVERY
    pr3.step()
reader_present = pr3.present
mv["on"] = False
for _ in range(int(31 / presence.CHECK_EVERY)):                  # then nothing at all for 31 s
    clock["t"] += presence.CHECK_EVERY
    pr3.step()
check("a seated reader (no face, but moving) stays present for 2 minutes; no face and no movement for 30 s = away",
      reader_present and not pr3.present, (reader_present, pr3.present))

import numpy as _np  # noqa: E402
md = presence.motion_detector()
still = _np.full((240, 320, 3), 100, _np.uint8)
moved = still.copy()
moved[60:180, 100:220] = 200
seq = [md(still), md(still), md(still), md(moved), md(still)]
check("the movement check: the same picture is still, a change is movement (32x24 grey thumbnail only)",
      seq == [False, False, False, True, True], seq)

check("the camera by name: 'C270' picks the C270 even when a built-in camera is listed first; no match -> index",
      presence.camera_index("C270", 0, ["Integrated Camera", "Logi C270 HD WebCam"]) == 1 and
      presence.camera_index("Brio", 0, ["Integrated Camera"]) == 0 and presence.camera_index("", 2, []) == 2)

notices.clear()
nb.push_notice = notices.append
_wait = nb.GREET_WAIT
nb.GREET_WAIT = 0
nb.STATE["last_activity"] = 0.0


class _Hearing:
    state = "hearing"


nb.MIC["_listener"] = _Hearing()
g_talking = nb.greet_on_arrival(600)                     # they started talking at once: no greeting over them
nb.MIC.pop("_listener", None)
nb.STATE["history"][:] = [{"role": "user", "content": "मुझे नींद नहीं आती"}, {"role": "assistant", "content": "..."}]
nb.STATE["reply_lang"] = "hi"                          # LANG-001: Hindi only after the person asked for it
g_hi = nb.greet_on_arrival(600)
nb.STATE["reply_lang"] = "en"
nb.STATE["history"][:] = [{"role": "user", "content": "I can't sleep"}, {"role": "assistant", "content": "..."}]
g_en = nb.greet_on_arrival(600)
nb.GREET_WAIT = _wait
nb.push_notice = _real_push
nb.STATE["history"].clear()
check("no greeting once they are talking; the greeting in Hindi in a Hindi session (asked for), else English",
      g_talking is False and g_hi and g_en and notices == [nb.GREETING_HI, nb.GREETING], (g_talking, notices))

_mic_saved = dict(nb.MIC)
nb.MIC["enabled"] = True
nb.STATE["last_request"] = 1000.0
w_recent = nb.session_watchdog(now=lambda: 1000.0 + 10)       # the app asked 10 s ago: keep the session
on_after_recent = nb.MIC["enabled"]
w_gone = nb.session_watchdog(now=lambda: 1000.0 + 31)         # nothing for 31 s: the app is gone
check("the app stops checking in for 30 s (crash / closed without Stop) -> session off: microphone and camera off; "
      "10 s quiet is not gone", w_recent is False and on_after_recent and w_gone and nb.MIC["enabled"] is False,
      (w_recent, on_after_recent, w_gone, nb.MIC["enabled"]))
nb.MIC.clear()
nb.MIC.update(_mic_saved)

# ---- QA 43: the panel's echo warning follows the listener - set when it appears, cleared when it goes
class _Live:
    no_echo_ref = "no echo cancellation: ... use headphones"


_lv, _told = _Live(), set()
_note0 = nb.MIC.get("note", "")
nb.sync_echo_note(_lv, _told)
n_set = nb.MIC.get("note")
nb.sync_echo_note(_lv, _told)                         # repeated: no change
_lv.no_echo_ref = None                                # headphones plugged in: the listener got its reference back
nb.sync_echo_note(_lv, _told)
n_cleared = nb.MIC.get("note")
nb.MIC["note"] = _note0
check("the echo warning is set when the reference is missing and cleared when it is back",
      n_set == _Live.no_echo_ref and n_cleared == "" and "echo" not in _told, (n_set, n_cleared, _told))

# ---- owner's live test: the bridge knows until when Nancy speaks (voice chunks handed to the app), Stop clears it
import base64 as _b64  # noqa: E402
nb.STATE["speaking_until"] = 0.0
_jid = nb.STATE["job"] + 100
nb.STATE["jobs"][_jid] = {"state": "done", "audio_done": True, "text": "", "audio": [
    {"seq": 0, "sr": 24000, "pcm": _b64.b64encode(b"\x00\x00" * 24000 * 2).decode()}]}        # 2 s of voice
_t0 = time.time()
req(f"/audio?job={_jid}&from=0")
req(f"/audio?job={_jid}&from=0")          # the app asks again (a timeout): the same chunk is not counted twice
sp_during = nb.nancy_speaking()
until = nb.STATE["speaking_until"] - _t0
req("/cancel", method="POST", body={})
sp_after_stop = nb.nancy_speaking()
check("the bridge knows Nancy speaks for the length of the voice chunks it handed out (each counted once); Stop ends it",
      sp_during and 1.8 < until < 2.3 and not sp_after_stop, (sp_during, round(until, 2), sp_after_stop))

# ---- review 48: the bridge knows WHAT she says WHEN (voice timeline) - the headset leak check uses that moment
nb.STATE["speaking_until"], nb.STATE["voice_timeline"] = 0.0, []
_jid2 = nb.STATE["job"] + 200
_pcm1s = _b64.b64encode(b"\x00\x00" * 24000).decode()
nb.STATE["jobs"][_jid2] = {"state": "streaming", "audio_done": False, "text": "", "ack_said": "Hmm, let me think.",
                           "audio": [{"seq": 0, "sr": 24000, "ack": True, "text": "", "said": "Hmm, let me think.",
                                      "pcm": _pcm1s},
                                     {"seq": 1, "sr": 24000, "text": "Thakaan ke kai kaaran hain.",
                                      "said": "थकान के कई कारण हैं।", "pcm": _pcm1s},
                                     {"seq": 2, "sr": 24000, "text": "A blood test helps.", "said": "A blood test helps.",
                                      "pcm": _pcm1s}]}
_t0 = time.time()
req(f"/audio?job={_jid2}&from=0")
first = nb.nancy_text(_t0 + 0.1, _t0 + 1.05)          # 0 - 1 s: the acknowledgement (+ nothing earlier)
middle = nb.nancy_text(_t0 + 2.0, _t0 + 3.0)          # QA 49: words from 1 s before - the 2nd (1-2 s) and 3rd (2-3 s)
late = nb.nancy_text(_t0 + 6.0, _t0 + 6.5)            # long after: nothing
_poll = req(f"/poll?job={_jid2}")["obj"]                # owner's live test: /poll after /audio crashed (a set in the job)
try:
    _poll_json = json.dumps(_poll, ensure_ascii=False)       # what _send does
except TypeError as _e:
    _poll_json = f"not sendable: {_e}"
check("the app can still ask how the reply is going after her voice was fetched (no internal fields sent)",
      _poll.get("job") == _jid2 and not any(k.startswith("_") for k in _poll)
      and not _poll_json.startswith("not sendable"), _poll_json[:200])
req("/cancel", method="POST", body={})
after_stop = nb.nancy_text(time.time() + 5, time.time() + 6)
check("the voice timeline: what she said in a moment (as SPOKEN - Devanagari, not the romanised caption); nothing "
      "long after; Stop trims it",
      first == "Hmm, let me think." and "थकान के कई कारण हैं।" in middle and "A blood test helps." in middle
      and "Thakaan" not in middle and late == "" and after_stop == "", (first, middle, late, after_stop))

# ---- QA 49: within a sentence each word has its time - a repeat said after those words no longer matches them
_base = 1000.0
nb.STATE["voice_timeline"] = [(_base + 7.0, _base + 12.0, "If you have liver problems, please ask your doctor first.")]
leak_words = nb.nancy_text(_base + 7.5, _base + 9.0)
person_words = nb.nancy_text(_base + 10.0, _base + 11.5)
import listen as _listen  # noqa: E402
check("her words are placed in time within the sentence: her leak at 7.5-9 s is hers, 'I have liver problems.' said "
      "at 10-11.5 s (after she said it, same sentence) is the person",
      _listen.echo_verdict("If you have liver problems", leak_words) == "hers"
      and _listen.echo_verdict("I have liver problems.", person_words) == "person", (leak_words, person_words))
nb.STATE["voice_timeline"] = []

# ---- review 56: while no microphone works, /mic says "reconnecting" - never "hearing" (the app forgets its turns)
class _TroubleLive:
    trouble = None


class _HearingListener:
    state = "hearing"


_tl, _told56 = _TroubleLive(), set()
_saved_mic = dict(state=nb.MIC["state"], enabled=nb.MIC["enabled"], note=nb.MIC.get("note", ""))
nb.MIC.update(state="listening", enabled=True, note="")
_tl.trouble = "the microphone is reconnecting (RuntimeError) - trying again every 5 s"
nb.sync_trouble(_tl, _told56)
during56 = nb.mic_state(_HearingListener())
_tl.trouble = None
nb.sync_trouble(_tl, _told56)
after56 = nb.mic_state(type("L", (), {"state": "idle"})())
check("review 56: while every microphone fails /mic reports 'reconnecting' (not 'hearing'); 'listening' again after",
      during56 == "reconnecting" and after56 == "listening" and nb.MIC.get("note", "") == "", (during56, after56))
# QA 57: Stop + Start while every microphone still fails keeps "reconnecting"
_tl.trouble = "the microphone is reconnecting (RuntimeError) - trying again every 5 s"
nb.sync_trouble(_tl, _told56)
_saved_live = (nb.MIC.get("_live"), nb.MIC.get("available"), nb.MIC.get("_failed"))
nb.MIC.update(_live=_tl, available=True, _failed=False)
nb.set_session(False)
nb.set_session(True)
restarted57 = nb.mic_state(type("L", (), {"state": "idle"})())
_tl.trouble = None
nb.sync_trouble(_tl, _told56)
recovered57 = nb.mic_state(type("L", (), {"state": "idle"})())
nb.MIC.update(_live=_saved_live[0], available=_saved_live[1], _failed=_saved_live[2])
check("QA 57: Stop + Start while every microphone still fails stays 'reconnecting'; 'listening' when one works",
      restarted57 == "reconnecting" and recovered57 == "listening", (restarted57, recovered57))
nb.set_session(False)
nb.MIC.update(**_saved_mic)

# ---- review 62 live check: a BACKGROUND search that finds nothing / fails adds no "say you could not find it" note
asked62 = []


def bg_adapter(p, messages, cancel):
    asked62.append(messages[-1]["content"])
    yield "Here is some general advice."


def ask62(text):
    asked62.clear()
    j = nb.start_job(text)
    for _ in range(80):
        if nb.STATE["jobs"][j]["state"] in ("done", "error"):
            break
        time.sleep(0.1)
    return asked62[-1] if asked62 else ""


nb.ADAPTERS["bg_test"] = bg_adapter
nb.STATE["config"]["providers"]["bg_test"] = {"type": "bg_test"}
_saved62 = (nb.STATE["provider"], nb.STATE["config"].get("web_lookup"), nb.web_lookup.lookup)
nb.STATE["provider"], nb.STATE["config"]["web_lookup"] = "bg_test", "auto"
nb.web_lookup.lookup = lambda text: (None, [])                     # nothing found
hi62 = ask62("रमेश कुमार को 2026 में कैंसर हुआ, इलाज क्या है?")     # a general health message: background
own66 = ask62("मुझे 2025 में डायबिटीज़ हुई, अब क्या खाऊं?")         # her own situation: not looked up at all
news62 = ask62("Who won the cricket test match today?")


def _offline(text):
    raise OSError("no connection")


nb.web_lookup.lookup = _offline                                    # no connection
off62 = ask62("What is a normal result for HbA1c?")
offnews62 = ask62("Who won the cricket test match today?")
nb.STATE["provider"], nb.STATE["config"]["web_lookup"], nb.web_lookup.lookup = _saved62
check("a background search (personal / health) that finds nothing or fails gets the neutral note (answer as usual, no "
      "web results or links) - not 'could not find / check'; a news question still gets that",
      "found nothing" not in hi62 and "could not check" not in off62 and "answer from your own knowledge" in hi62
      and "do not mention a web search" in off62 and "found nothing" in news62 and "could not check" in offnews62,
      (hi62[:200], off62[:200], news62[:120], offnews62[:120]))
check("owner decision (middle way): someone's own health situation is not looked up - no web note of any kind",
      "web" not in own66.lower() and "found nothing" not in own66 and "could not check" not in own66, own66[:200])
invented = ("Naveentam upchaar mein imyoonotherepi shaamil hain. Web results: naveentam kainsar upchaar - "
            "[https://www.cancer.org.in/latest-cancer-treatments/](https://www.cancer.org.in/latest-cancer-treatments/) "
            "and see www.example.org/page or [the guide](https://x.org/a).")
cleaned = nb.strip_stage(invented)
check("a link the AI writes itself is removed (the words of a Markdown link stay, every address goes; no sentence lost)",
      "http" not in cleaned and "www." not in cleaned and "the guide" in cleaned and "imyoonotherepi" in cleaned, cleaned)

# ---- RAG-003a (PRD #17, G1): the emergency message is shown AND handed to the voice BEFORE a web lookup starts. On
# a41ceec a message that was both an emergency and a lookup question waited for the whole lookup.
_said003 = []                                   # (time, text) of everything handed to the voice
_seen003 = {}


def _fake_synth(cfg, text, pace=1):
    _said003.append((time.perf_counter(), text))
    return 16000, b"\x00\x00" * 160


def _slow_lookup(text):
    _seen003["at"] = time.perf_counter()
    j = nb.STATE["jobs"][nb.STATE["job"]]
    _seen003["text"] = j.get("text", "")
    time.sleep(1.5)                             # a slow search
    return ("Web results: (fixture)", [])


_saved003 = (nb.STATE["provider"], nb.STATE["config"].get("web_lookup"), nb.web_lookup.lookup, nb.tts_cfg,
             nb.voice.synthesize, nb.voice.pick_ack)
nb.ADAPTERS["bg_test"] = bg_adapter
nb.STATE["provider"], nb.STATE["config"]["web_lookup"] = "bg_test", "auto"
nb.web_lookup.lookup = _slow_lookup
nb.tts_cfg = lambda: {"type": "fake"}
nb.voice.synthesize = _fake_synth
nb.voice.pick_ack = lambda *a, **k: None
_res003 = {}
for _q in ("Someone collapsed and is not breathing! Who won the cricket match today?",
           "कोई बेहोश हो गया है और सांस नहीं ले रहा! आज क्रिकेट मैच किसने जीता?"):
    _said003.clear()
    _seen003.clear()
    _hi = bool(nb._DEVANAGARI.search(_q))
    nb.STATE["reply_lang"] = "hi" if _hi else "en"     # LANG-001: the Hindi case is a Hindi session (asked for)
    _msg = nb.safety.message(_q, nb.STATE["config"], hindi=_hi)
    assert _msg and nb.web_lookup.wants_lookup(_q, "auto"), "fixture must be an emergency AND a lookup question"
    _j = nb.start_job(_q)
    for _ in range(100):
        if nb.STATE["jobs"][_j]["state"] in ("done", "error", "cancelled") and nb.STATE["jobs"][_j].get("audio_done"):
            break
        time.sleep(0.1)
    _first = _said003[0] if _said003 else (None, "")
    _res003[_q[:20]] = {"shown before lookup": _msg.split(".")[0] in _seen003.get("text", ""),
                        # the voice has its own thread: it starts on the message WHILE the 1.5 s lookup runs (within
                        # 0.5 s of its start) - on a41ceec only after the lookup had finished
                        "spoken during the lookup, not after": _first[0] is not None and "at" in _seen003 and
                        _first[0] < _seen003["at"] + 0.5 and _msg.split(".")[0] in _first[1]}


def _interrupting_lookup(text):                 # the person interrupts while the search runs
    nb.STATE["cancel"].set()
    time.sleep(0.3)
    return ("Web results: (fixture)", [])


nb.web_lookup.lookup = _interrupting_lookup
nb.STATE["reply_lang"] = "en"                       # LANG-001: back to the English session
nb.STATE["history"].clear()
_qi = "Someone collapsed and is not breathing! Who won the cricket match today?"
_msgi = nb.safety.message(_qi, nb.STATE["config"], hindi=False)
_ji = nb.start_job(_qi)
for _ in range(60):
    if nb.STATE["jobs"][_ji]["state"] in ("done", "error", "cancelled"):
        break
    time.sleep(0.1)
_jobi = nb.STATE["jobs"][_ji]
_res003["interrupted during the lookup"] = {
    "cancelled": _jobi["state"] == "cancelled",
    "message still shown": _msgi.split(".")[0] in _jobi.get("text", ""),
    "message in history": any(h["role"] == "assistant" and _msgi.split(".")[0] in h["content"]
                              for h in nb.STATE["history"])}
nb.STATE["history"].clear()
(nb.STATE["provider"], nb.STATE["config"]["web_lookup"], nb.web_lookup.lookup, nb.tts_cfg, nb.voice.synthesize,
 nb.voice.pick_ack) = _saved003
check("RAG-003a (PRD #17): an emergency + a web-lookup question - the emergency message is shown before the lookup "
      "starts and spoken while it runs (English and Hindi; it waited for the whole lookup); interrupted during the "
      "lookup, the message stays in the captions and the history",
      all(all(v.values()) for v in _res003.values()), _res003)

print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
