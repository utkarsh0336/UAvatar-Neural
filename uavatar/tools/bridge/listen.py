"""Nancy's ears (F3 turn-taking, F26 noise / echo suppression, voice parts of F4 F5 F10 F25). Free, offline, CPU.

Pipeline per 32 ms frame (16 kHz mono):
  mic  ──┐
         ├─ AEC: Nancy's own voice is removed. Reference = what the PC actually plays (speaker loopback), aligned by a
  ref  ──┘       delay estimate (GCC-PHAT), then a partitioned-block frequency-domain NLMS filter (128 ms of echo
                 path) with a double-talk detector; a residual-echo suppressor removes what is left.
         ─ noise floor: an adaptive estimate of steady background noise (fans, hum) - speech must stand out from it
         ─ VAD: Silero v6 (ships with faster-whisper) on the cleaned signal; stricter while Nancy is talking
         ─ turn-taking: a turn ends after a pause (0.75 s); if the words so far end mid-thought ("and", "because",
           "um", "और", "तो"...) it waits longer (up to 1.6 s) - a quick Whisper pass decides
         ─ barge-in: the person talking over Nancy for 0.3 s stops her (F4)
         ─ back-channel: during a long turn, a short pause gets a nod (F25 / F5)
         ─ Whisper "small" transcribes the turn (language auto: English / Hindi); low confidence is flagged (F10)

Live input: soundcard (default microphone + loopback of the default speaker). Without a microphone the listener
reports "no microphone" and the app works as before (typed input). Tests feed arrays instead (test_listen.py).
"""
import collections
import itertools
import os
import queue
import random
import re

_DEVANAGARI_RE = re.compile('[ऀ-ॿ]')
import threading
import time
import warnings

import numpy as np

SR = 16000
FRAME = 512                               # 32 ms (Silero v6 frame)
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- voice activity (Silero v6, ONNX)
class SileroVAD:
    def __init__(self):
        import importlib.util
        import onnxruntime as ort
        # only the model FILE is needed: find the package folder without importing it (importing faster_whisper loads
        # ctranslate2, which Windows Smart App Control can block - voice detection must keep working regardless)
        spec = importlib.util.find_spec("faster_whisper")
        path = os.path.join(os.path.dirname(spec.origin), "assets", "silero_vad_v6.onnx")
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self.s = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self.h = np.zeros((1, 1, 128), np.float32)
        self.c = np.zeros((1, 1, 128), np.float32)
        self.ctx = np.zeros(64, np.float32)

    def __call__(self, frame):
        x = np.concatenate([self.ctx, frame.astype(np.float32)])[None, :]
        self.ctx = frame[-64:].astype(np.float32)
        p, self.h, self.c = self.s.run(None, {"input": x, "h": self.h, "c": self.c})
        return float(np.asarray(p).ravel()[0])


# ---------------------------------------------------------------- echo cancellation
class DelayEstimator:
    """Bulk delay between the loopback reference and the microphone (GCC-PHAT on ~2 s windows of Nancy talking)."""

    def __init__(self, max_delay=0.5):
        self.max = int(max_delay * SR)
        self.mic, self.ref = [], []
        self.delay = 0                                   # until measured, the 192 ms filter covers the delay itself
        self.confident = False

    def feed(self, mic, ref):
        if np.sqrt(np.mean(ref ** 2)) < 1e-3:
            return
        self.mic.append(mic)
        self.ref.append(ref)
        if len(self.mic) * len(mic) >= 2 * SR:
            m, r = np.concatenate(self.mic), np.concatenate(self.ref)
            self.mic, self.ref = [], []
            n = 1 << int(np.ceil(np.log2(len(m) + len(r))))
            M, Rf = np.fft.rfft(m, n), np.fft.rfft(r, n)
            G = M * np.conj(Rf)
            cc = np.fft.irfft(G / (np.abs(G) + 1e-9), n)
            cc = np.concatenate([cc[-self.max:], cc[:self.max + 1]])
            lag = int(np.argmax(np.abs(cc))) - self.max
            peak = np.max(np.abs(cc)) / (np.mean(np.abs(cc)) + 1e-9)
            if 0 <= lag < self.max and peak > 8:
                self.delay = lag if not self.confident else int(0.7 * self.delay + 0.3 * lag)
                self.confident = True


class AEC:
    """Partitioned-block frequency-domain NLMS (overlap-save), block L, P partitions -> P*L taps of echo path,
    Geigel double-talk detector (no adaptation while the person talks over Nancy), residual echo suppression."""

    def __init__(self, L=256, P=12, mu=0.7):              # 12 x 256 = 192 ms of echo path
        self.L, self.P, self.mu = L, P, mu
        self.W = np.zeros((P, L + 1), complex)
        self.X = np.zeros((P, L + 1), complex)
        self.xprev = np.zeros(L)
        self.pw = np.full(L + 1, 1e-3)
        self.refmax = np.zeros(int(0.1 * SR / L) + 1)
        self.erle_num = self.erle_den = 1e-9
        self.erle_s = 1.0

    def process(self, d, x):
        """d: mic block (L), x: aligned reference block (L) -> (cleaned block, echo-estimate energy)"""
        L = self.L
        xb = np.concatenate([self.xprev, x])
        self.xprev = x
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = np.fft.rfft(xb)
        y = np.fft.irfft((self.W * self.X).sum(axis=0))[L:]
        e = d - y
        self.refmax = np.roll(self.refmax, 1)
        self.refmax[0] = np.max(np.abs(x))
        pd, pe = float(np.mean(d ** 2)), float(np.mean(e ** 2))
        # double talk (the person speaks over Nancy) = the residual suddenly large compared with how well the filter
        # has been doing; judged only once it has converged (before that, everything is echo still to be learned)
        if self.refmax[0] > 1e-3:
            self.erle_s = 0.95 * self.erle_s + 0.05 * (pd / (pe + 1e-12))
        converged = self.erle_s > 6.0                       # > ~8 dB
        double_talk = converged and pe > 0.25 * pd and pd > 1e-7
        self.pw = 0.9 * self.pw + 0.1 * np.abs(self.X[0]) ** 2
        if not double_talk and self.refmax[0] > 1e-4:
            E = np.fft.rfft(np.concatenate([np.zeros(L), e]))
            G = self.mu * np.conj(self.X) * E / (self.pw * self.P + 1e-6)
            g = np.fft.irfft(G, axis=1)
            g[:, L:] = 0.0                                     # gradient constraint
            self.W += np.fft.rfft(g, axis=1)
        if self.refmax[0] > 1e-3:
            self.erle_num += np.mean(d ** 2)
            self.erle_den += np.mean(e ** 2)
        # residual echo suppression: attenuate bins where the echo estimate dominates
        # (compared with the echo LEFT after cancellation - the full echo estimate divided by the achieved reduction;
        #  comparing with the full estimate also wiped out the person's voice whenever both talk at once)
        Ef, Yf = np.fft.rfft(e), np.fft.rfft(y)
        gain = np.clip(1.0 - 2.0 * np.abs(Yf) ** 2 / (self.erle_s * np.abs(Ef) ** 2 + 1e-9), 0.08, 1.0)
        out = np.fft.irfft(Ef * gain, n=L)
        return out, float(np.mean(y ** 2))

    def erle_db(self):
        return 10 * np.log10(self.erle_num / self.erle_den)


# ---------------------------------------------------------------- the listener
HOLD_WORDS = re.compile(r"\b(and|end|but|so|or|because|like|um+|uh+|er+|then|which|that|if|when|the|a|to|of|my|for)\s*$|"
                        r"(और|लेकिन|तो|कि|क्योंकि|मतलब|जैसे|अगर|जब|का|की|के)\s*$", re.I)


# Turn ids (on speech_start / speech_end / utterance / noise; the app pairs events by them). Each listener gets its
# own block of TURN_ID_RANGE ids, starting at a random block, so a reconnect or a restarted bridge never reuses an id
# the app may still hold. All ids stay below TURN_ID_BASES * TURN_ID_RANGE = 2.1e9 < 2^31 (the app's int32);
# a block holds 100000 turns - far more than one listener ever hears.
TURN_ID_RANGE = 100_000
TURN_ID_BASES = 21_000


class Listener:
    """Feed (mic, ref) frames of FRAME samples; events come out of .events (a Queue of dicts)."""

    MAX_TURN = 30.0              # seconds: after this the turn ends at the next short pause (not mid-word)
    HARD_MAX_TURN = 40.0         # seconds: ... or here at the latest
    SPLIT_PAUSE = 0.2            # seconds: the short pause that ends an over-long turn
    CONTINUE_WINDOW = 2.0        # seconds: speech resuming this soon after such a split continues it
    HOLD_WINDOW = 3.0            # seconds: only the end of the turn is transcribed to find a hold word ("and", "um")
    WHOLE_READ = 6.0             # seconds: a turn up to this long is read whole at the pause (reused as the final text)

    _generation = itertools.count(random.SystemRandom().randrange(TURN_ID_BASES))   # differs per listener / run

    def __init__(self, transcribe, nancy_speaking=lambda: False, end_pause=0.75, hold_pause=1.6, background=False,
                 pad_before=0.5, pad_after=0.3):
        """background=True (live microphone): Whisper runs on its own worker thread, never on the capture thread, so
        capture, barge-in and end-of-turn detection are not delayed. False: inline (offline tests, step by step)."""
        self.transcribe = transcribe                      # fn(audio float32 16 kHz) -> (text, lang, confidence)
        self.background = background
        # jobs by priority: 0 = end-of-turn check (small, the person is waiting on it), 1 = full transcription
        self._jobs = queue.PriorityQueue()
        self._order = itertools.count()                   # same priority: first come, first served
        self._stopped = False                             # set by stop(): nothing more is transcribed
        self._frame_at = time.time()                      # capture time of the latest frame (events' "at")
        self._job_started = None                          # when the running transcription began (hung check)

        self._turn_id = 0                                 # results of an older turn are ignored
        self._lock = threading.Lock()                     # _turn_id / pending_quick: capture thread vs worker
        if background:
            threading.Thread(target=self._worker, daemon=True).start()
        self.nancy_speaking = nancy_speaking
        # headset (no echo reference): what is heard while she speaks is checked against HER words before it is
        # reported (docs/Listening_Rules.md "Headsets") - set by LiveInput; nancy_text() = what she is saying
        self.headset_mode = False
        self.nancy_text = lambda: ""
        self._deferred = None                             # None | "pending" (heard while she speaks: not yet reported)
        # review 49: loudness - her leak from the earcups is faint, the wearer's voice into the mic is loud
        self._leak = collections.deque(maxlen=300)        # speech-like frame power heard while she speaks, nobody else
        self._turn_pow = []                               # speech frame power of the turn being checked
        self._leak_lock = threading.Lock()                # _leak: capture thread (learn, read) vs worker (learn)
        self.headset_notes = queue.SimpleQueue()          # "headset: ... dB" lines for the bridge log (thread-safe)
        self._defer_req, self._defer_text, self._defer_at, self._defer_n = False, None, None, 0
        # one voice per session (docs/Listening_Rules.md "One voice per session"): speaker_id.VoiceLock or None (every
        # voice is answered). While she speaks, a turn starts silently ("pending") until its voice is checked; "other" =
        # another voice: it never stops her
        self.voice = None
        self._vwait, self._vwait_at = None, None
        # office (owner 2026-11-19): the learned voice's loudness (the person is the nearest talker), the stretches of
        # the turn in another voice (cut out before Whisper; they do not keep the turn open)
        self._my_level = None
        self._now_other, self._win_at, self._other_spans, self._quiet = False, 0, [], 0.0
        # reading while the person talks: parts of a long turn read at its pauses, the rest when it ends
        self._part_from, self._parts_n, self._part_res = 0, 0, {}
        self._part_seq, self._spec, self._dropped = 0, None, set()
        self.vad = SileroVAD()
        self.aec = AEC()
        self.delay = DelayEstimator()
        self.events = queue.Queue()
        self.end_pause, self.hold_pause = end_pause, hold_pause
        # speech padding (bridge_config "listening": vad_pad_before / vad_pad_after): sound kept before the first
        # speech frame (a soft first word: "Hi", "And") and after the last one (a soft ending: "please", "fine")
        self._lead = max(1, int(round(pad_before * SR / FRAME)))
        self.pad_after = float(pad_after)
        self.refbuf = np.zeros(SR)                        # reference history for the delay line
        self.noise = 1e-4                                 # adaptive steady-noise power
        self.state = "idle"                               # idle | hearing
        self.turn = []
        self.speech_frames = 0
        self.silence = 0.0
        self.since_backchannel = 0.0
        self.turn_len = 0.0
        self._over = False                                # turn passed MAX_TURN: end at the next short pause
        self._split_until = -1.0                          # speech starting before this continues a split turn
        self._cont = False                                # the current turn continues a split one
        # id of the current turn: on its speech_start, speech_end AND its utterance / noise
        self._turn_seq = (next(Listener._generation) % TURN_ID_BASES) * TURN_ID_RANGE
        self.pending_quick = None
        self.level = 0.0
        self.t = 0.0
        self.stats = {"frames": 0, "speech": 0}
        self._lv = {"speech": [], "room": [], "peak": 0.0, "clip": 0, "n": 0}   # input levels (take_levels)
        self._blk_mic = np.zeros(0)
        self._blk_ref = np.zeros(0)
        self._out = np.zeros(0)
        self._echo = 0.0
        self._applied = 0
        self._locked = False
        self._gap = 0
        self._poor = 0.0

    def _leak_level(self):
        with self._leak_lock:
            return float(np.median(list(self._leak))) if len(self._leak) >= LEAK_MIN else None

    def louder(self):
        """review 49: is the turn being checked clearly LOUDER than her leak (the wearer's voice into the mic)? True /
        False; None while her leak level is not known yet (then the words decide)."""
        leak = self._leak_level()
        if leak is None or len(self._turn_pow) < 5:
            return None
        return float(np.median(self._turn_pow)) > leak * LOUDER

    def margin_db(self):
        """the turn's loudness over her leak level in dB (the log; None while unknown)"""
        leak = self._leak_level()
        if leak is None or not self._turn_pow:
            return None
        return 10.0 * float(np.log10(max(float(np.median(self._turn_pow)), 1e-12) / max(leak, 1e-12)))

    def _learn_turn(self, turn_pow):
        """QA 50 / review 52: her level comes ONLY from turns judged hers by their words - every one counts (one LOUDER
        or more above it is already the wearer and never gets here, so it cannot climb past the wearer). Faint sound
        that never became a turn is never used: faint by selection, even as a starting value it made her first real
        leak look like the wearer (and that leak was then never learned)."""
        if not turn_pow:
            return False
        leak = self._leak_level()
        if leak is not None and float(np.median(turn_pow)) > leak * LOUDER:
            return False                                  # the wearer's loudness: never her level
        with self._leak_lock:
            self._leak.extend(turn_pow)
        return True

    def take_headset_notes(self):
        notes = []
        while True:
            try:
                notes.append(self.headset_notes.get_nowait())
            except queue.Empty:
                return notes

    def _her_words(self, start, end):
        """What Nancy said while this turn was heard (the bridge's voice timeline); a nancy_text without times (tests,
        older callers) gives her whole current reply."""
        try:
            return self.nancy_text(start, end)
        except TypeError:
            return self.nancy_text()

    def take_levels(self):
        """The microphone's levels since the last call (the bridge logs them once a minute): speech and room in dBFS,
        the loudest peak, clipped frames - and a hint when speech is too quiet or too loud."""
        lv, self._lv = self._lv, {"speech": [], "room": [], "peak": 0.0, "clip": 0, "n": 0}
        if not lv["speech"] or not lv["n"]:
            return None
        db = (lambda pw: 10 * np.log10(max(pw, 1e-12)))
        sp, rm = db(float(np.median(lv["speech"]))), db(float(np.median(lv["room"]))) if lv["room"] else None
        clip = 100.0 * lv["clip"] / lv["n"]
        hint = ""
        if sp < -45:
            hint = " - speech is quiet: sit closer or raise the microphone level in Windows"
        elif clip > 0.5:
            hint = " - speech clips: lower the microphone level in Windows"
        elif rm is not None and sp - rm < 15:
            hint = " - the room is loud next to the speech: a headset microphone would help"
        return (f"level: speech {sp:.0f} dBFS" + (f", room {rm:.0f} dBFS ({sp - rm:.0f} dB apart)" if rm is not None
                                                   else "") +
                f", peak {20 * np.log10(max(lv['peak'], 1e-6)):.0f} dBFS, clipped {clip:.1f}% of frames" + hint)

    def reset_turn(self):
        with self._lock:
            self.state, self.turn, self.speech_frames, self.pending_quick, self.silence = "idle", [], 0, None, 0.0
            self._turn_id += 1
            self._deferred = None                         # a turn held back on a headset is cut off too
            self._vwait = None
            self._new_turn_state()
            self._part_res.clear()

    # ---- transcription (inline or on the worker thread)
    def stop(self):
        """End the worker thread (the microphone failed / a new listener replaces this one). Audio still queued is
        dropped, not transcribed: it would only slow down the listener that replaces this one."""
        self._stopped = True
        while True:
            try:
                self._jobs.get_nowait()
                self._jobs.task_done()                    # dropped, not transcribed
            except queue.Empty:
                break
        self._put(-1, None)

    def _put(self, prio, job):
        self._jobs.put((prio, next(self._order), job))

    HUNG_AFTER = 120.0           # seconds: a transcription running longer than this is hung (not "transcribing")

    def transcribing(self):
        """A transcription is queued or running AND progressing: the end of a turn is still to come (the app keeps
        waiting). One running over HUNG_AFTER is hung: then False, so the app does not wait for it forever.
        The queue counts a job as unfinished from put() until task_done(), atomically."""
        if self._jobs.unfinished_tasks == 0:
            return False
        started = self._job_started
        return started is None or time.time() - started < self.HUNG_AFTER

    def _worker(self):
        while True:
            _, _, job = self._jobs.get()
            try:
                if job is None or self._stopped:
                    return
                self._job_started = time.time()
                self._run_job(*job)
            except Exception as e:  # noqa: BLE001 - one bad result must not end listening
                self._emit("transcribe_error", text=str(e)[:120])
            finally:
                self._job_started = None
                self._jobs.task_done()                    # also on errors: wait_idle / transcribing never stick

    def _run_job(self, kind, turn_id, audio, extra):
        if kind in ("quick", "echo") and turn_id != self._turn_id:
            return                                        # outdated check: skip it, don't transcribe it
        if kind == "final":
            rest, full = audio
            n_samples, cont, split, turn, stopped, parted = extra
            stopped = None if split else stopped          # handed over at 30 s: the person did not stop
            qf, self._qfull = getattr(self, "_qfull", None), None
            try:
                if not parted and qf is not None and len(qf[0]) >= len(rest) and np.array_equal(qf[0][:len(rest)], rest):
                    res = qf[1]                           # UAV-034: the pause check already read exactly this speech
                else:
                    res = self._joined(turn, rest) if parted else self.transcribe(rest, quick=False)
            except Exception as e:  # noqa: BLE001 - a failed transcription must not stop listening
                res = ("", None, 0.0)
                self._emit("transcribe_error", text=str(e)[:120])
            try:
                self._emit_utterance(res, n_samples, cont, split, turn, audio=full, stopped=stopped, parts=parted)
            except Exception:  # noqa: BLE001 - a bad result still closes its turn for the app
                self._emit("noise", turn=turn)
                raise
            return
        if kind == "part":
            try:
                res = self.transcribe(audio, quick=False)
            except Exception as e:  # noqa: BLE001
                res = ("", None, 0.0)
                self._emit("transcribe_error", text=str(e)[:120])
            turn, k = extra
            self._part_res.setdefault(turn, []).append((k, res, len(audio)))
            with self._lock:                              # its text is also this pause's end-of-turn check
                if turn_id == self._turn_id and self.state == "hearing" and self.pending_quick is False:
                    self.pending_quick = res[0] or ""
            return
        try:
            res = self.transcribe(audio, quick=(kind == "quick" and extra != "whole"))
        except Exception as e:  # noqa: BLE001 - a failed transcription must not stop listening
            res = ("", None, 0.0)
            self._emit("transcribe_error", text=str(e)[:120])
        if kind == "echo":
            with self._lock:
                if turn_id == self._turn_id and self._deferred == "pending":
                    self._defer_text = res[0] or ""
        elif kind == "deferred":
            # a turn heard while she spoke on a headset, not yet reported: decided on its WHOLE text - reported (start,
            # end, text) unless it is her own voice
            n_samples, cont, split, turn, start_at, end_at, silence, louder, turn_pow, db = extra
            level = "level not known yet" if db is None else f"{round(db) + 0:+d} dB over her leak"
            if louder is not True and is_echo(res[0] or "", self._her_words(start_at, end_at)):
                learned = self._learn_turn(turn_pow)      # it WAS her leak: learn its level (if it cannot drift up)
                self.headset_notes.put(f"headset: her own voice, dropped ({level}"
                                          + ("" if learned else "; level not learned") + ")")
                return
            if louder is not True:
                self.headset_notes.put(f"headset: the person by words ({level})")
            if self._other_voice(res, audio):
                return
            self._emit("speech_start", at=start_at, barge_in=True, turn=turn)
            self._emit("speech_end", at=end_at, turn=turn, split=split, continuation=cont, silence=silence)
            self._emit_utterance(res, n_samples, cont, split, turn)
        elif kind == "voicewait":
            # heard over her while the voice was not yet confirmed: reported in full only in the learned voice (or a
            # call for help) - another voice never stopped her and is not reported at all
            n_samples, cont, split, turn, start_at, end_at, silence = extra
            if self._other_voice(res, audio):
                return
            self._emit("speech_start", at=start_at, barge_in=True, turn=turn)
            self._emit("speech_end", at=end_at, turn=turn, split=split, continuation=cont, silence=silence)
            self._emit_utterance(res, n_samples, cont, split, turn)
        elif kind == "quick":
            with self._lock:                              # only the check of THIS turn, still waiting, gets the result
                if turn_id == self._turn_id and self.state == "hearing" and self.pending_quick is False:
                    self._qfull = (audio, res) if extra == "whole" else None
                    self.pending_quick = res[0] or ""
        else:
            try:
                self._emit_utterance(res, *extra, audio=audio)
            except Exception:  # noqa: BLE001 - a bad result still closes its turn for the app
                self._emit("noise", turn=extra[3] if len(extra) > 3 else 0)
                raise

    def _quick(self, audio):
        # UAV-034: a turn of up to WHOLE_READ s is read whole at full quality (its end shows any hold word), and the
        # final reading reuses it when only silence followed - one pass instead of check + final. Longer: tail only.
        whole = (len(audio) <= int(self.WHOLE_READ * SR) and not self._other_spans
                 and not getattr(self, "_now_other", False)    # another voice in the turn: the old tail check
                 and not self.nancy_speaking()                 # over Nancy's voice: the old check too
                 and not self._parts_n and self._spec is None) # parts already read: the final text joins them, so a
        #                                                        whole reading could never be reused (UAV-035)
        tail = audio if whole else audio[-int(self.HOLD_WINDOW * SR):]   # only the end matters for a hold word
        if self.background:
            with self._lock:
                self.pending_quick = False                    # requested; result arrives from the worker
                turn_id = self._turn_id
            self._put(0, ("quick", turn_id, tail, "whole" if whole else None))
        else:
            res = self.transcribe(tail, quick=not whole)
            self._qfull = (tail, res) if whole else None
            self.pending_quick = res[0]

    def wait_idle(self, timeout=30.0):
        """Tests: wait until the worker has transcribed everything queued so far."""
        t_end = time.time() + timeout
        while self.transcribing() and time.time() < t_end:
            time.sleep(0.05)
        time.sleep(0.05)

    def _emit(self, kind, at=None, **kw):
        # at: when it happened on the bridge's clock = the CAPTURE time of the audio frame that decided it (not when
        # it was processed - a listener running behind still reports the true moment; the app judges Stop by it)
        self.events.put(dict(kind=kind, t=round(self.t, 2), at=round(self._frame_at if at is None else at, 3), **kw))

    def realign(self):
        """The speaker's sound was reopened (a new device / headphones, review 44): measure the delay afresh and
        start echo cancellation over - the old delay and echo path belong to the old device."""
        self.delay = DelayEstimator()
        self.aec = AEC()
        with self._leak_lock:                             # review 50: her leak level belongs to the old device
            self._leak.clear()
        self._locked, self._poor, self._applied = False, 0.0, 0

    def feed(self, mic, ref, captured_at=None):
        """One frame. captured_at: the wall-clock time its last sample was recorded (the input knows it; without it
        the time of this call is used)."""
        self._frame_at = captured_at if captured_at is not None else time.time()
        mic = mic.astype(np.float64)
        ref = ref.astype(np.float64)
        self.refbuf = np.concatenate([self.refbuf[len(ref):], ref])
        self.delay.feed(mic, ref)
        # apply the measured bulk delay (minus a 20 ms margin) once it is reliable, then LOCK it: while the person talks
        # over Nancy the estimate wobbles, and a reset at that moment loses the learned echo path. It is re-measured
        # only if cancellation stays poor (< 3 dB for 4 s of Nancy speaking) - i.e. the audio setup really changed.
        if np.sqrt(np.mean(ref ** 2)) > 1e-3:
            self._poor = self._poor + len(ref) / SR if self.aec.erle_s < 2.0 else 0.0
        if self.delay.confident and (not self._locked or self._poor > 4.0):
            want = max(0, self.delay.delay - int(0.02 * SR))
            if abs(want - self._applied) > int(0.015 * SR):
                self._applied = want
                self.aec = AEC()
            self._locked, self._poor = True, 0.0
        d = self._applied
        aligned = self.refbuf[len(self.refbuf) - len(ref) - d:len(self.refbuf) - d]
        # AEC works in blocks of 256: buffer
        self._blk_mic = np.concatenate([self._blk_mic, mic])
        self._blk_ref = np.concatenate([self._blk_ref, aligned])
        L = self.aec.L
        while len(self._blk_mic) >= L:
            o, ech = self.aec.process(self._blk_mic[:L], self._blk_ref[:L])
            self._out = np.concatenate([self._out, o])
            self._echo = 0.7 * self._echo + 0.3 * ech
            self._blk_mic, self._blk_ref = self._blk_mic[L:], self._blk_ref[L:]
        while len(self._out) >= FRAME:
            self._frame(self._out[:FRAME].astype(np.float32))
            self._out = self._out[FRAME:]

    def _frame(self, x):
        dt = FRAME / SR
        self.t += dt
        self.stats["frames"] += 1
        p = float(np.mean(x.astype(np.float64) ** 2))
        self.level = p
        prob = self.vad(x)
        nancy = self.nancy_speaking() or self._echo > 1e-5
        # steady noise: tracks the floor when nobody speaks (slow up, fast down). Up at most NOISE_RISE per frame
        # (owner 2026-11-18): the low-scored first frames of a short word ("Okay.") raised it ~10 000-fold in a few
        # frames and the rest of the word was not loud enough over it; a fan in a quiet room is learned in ~3-4 s.
        # Exact zeros (a muted / stuck microphone) teach nothing, and it never falls below NOISE_MIN (QA 58: after
        # 10 s of zeros it fell to 5e-19 and took ~20 s to climb back to a fan)
        if prob < 0.3 and np.any(x):
            if p > self.noise:
                self.noise = min(0.995 * self.noise + 0.005 * p, self.noise * NOISE_RISE)
            else:
                self.noise = max(0.9 * self.noise + 0.1 * p, NOISE_MIN)
        if self.headset_mode and prob > 0.5 and self._deferred == "pending":
            self._turn_pow.append(p)                      # the loudness of the turn being checked (review 49)
        residual_echo = self._echo / max(1.0, self.aec.erle_s)      # what is left of Nancy after cancellation
        loud_enough = p > max(6.0 * self.noise, (4.0 * residual_echo) if nancy else 0.0, 1e-6)
        # a short answer ("No.") scores only 0.4-0.6: while she is silent, a frame CLEARLY louder than the room
        # (CLEAR_LOUD x its power, 20 dB) counts from 0.4 (owner 2026-11-18, docs/Listening_Rules.md "Short answers")
        speech = loud_enough and (prob > (0.7 if nancy else 0.6) or
                                  (not nancy and prob > CLEAR_PROB and p > CLEAR_LOUD * max(self.noise, 1e-9)))
        lv = self._lv
        lv["n"] += 1
        lv["peak"] = max(lv["peak"], float(np.max(np.abs(x))) if len(x) else 0.0)
        lv["clip"] += int(np.any(np.abs(x) >= 0.98))
        if len(lv["speech"]) < 4000:
            (lv["speech"] if speech else lv["room"]).append(p)
        if speech:
            self.stats["speech"] += 1
        if self.state == "idle":
            if speech:
                self.speech_frames += 1
                self.turn.append(x)
                if self.speech_frames * dt >= (0.30 if nancy else 0.16) and not self._far():   # clicks / far voices
                    self.state = "hearing"
                    self.silence = 0.0
                    self.turn_len = self.speech_frames * dt
                    self.since_backchannel = 0.0
                    self._over = False
                    self._cont = self.t <= self._split_until
                    self._turn_seq += 1                   # the app pairs this start with its utterance / noise
                    self._new_turn_state()
                    if self._cont:
                        # the person is still talking after an over-long turn was handed over: a continuation,
                        # never an interruption of her answer
                        self._emit("speech_start", barge_in=False, continuation=True, turn=self._turn_seq)
                    elif self.headset_mode and self.nancy_speaking():
                        # a headset while she speaks: maybe her own voice from the earcups - checked first
                        self._deferred, self._defer_req, self._defer_text, self._defer_n = "pending", False, None, 0
                        self._turn_pow = [float(np.mean(np.asarray(f, np.float64) ** 2)) for f in self.turn]
                        self._defer_at = self._frame_at
                    elif nancy and self.voice is not None and self.voice.learned:
                        # over her: stop her only in the learned voice - checked after VOICE_CHECK s of the turn
                        self._vwait, self._vwait_at = "pending", self._frame_at
                    else:
                        self._emit("speech_start", barge_in=bool(nancy), turn=self._turn_seq)
            elif self.speech_frames and self._gap < 1:      # tolerate a one-frame dip inside a word
                self._gap += 1
                self.turn.append(x)
                return
            else:
                self.speech_frames = 0
                self.turn = self.turn[-self._lead:]       # keep the lead-in (a short first word: 'Hi', 'And')
            self._gap = 0
            return
        # hearing
        self.turn.append(x)
        self.turn_len += dt
        self.since_backchannel += dt
        if self._deferred == "pending" and self.louder() is True:
            self._deferred = None                         # clearly the wearer's voice (review 49): a barge-in, now
            self.headset_notes.put(f"headset: the wearer by loudness ({round(self.margin_db()) + 0:+d} dB over her leak)")
            self._emit("speech_start", at=self._defer_at, barge_in=True, turn=self._turn_seq)
        if self._deferred == "pending":
            # the checks while it is heard can only make a barge-in EARLIER; dropping a turn is decided on its whole
            # text when it ends (QA 47 / review 47: "Is that a ..." of a real question looked like her words)
            if self._defer_text is not None:
                verdict = echo_verdict(self._defer_text, self._her_words(self._defer_at, self._frame_at))
                self._defer_text, self._defer_req = None, False
                if verdict == "person":
                    self._deferred = None                 # the person talks over her: a real barge-in, now
                    self._emit("speech_start", at=self._defer_at, barge_in=True, turn=self._turn_seq)
            elif (not self._defer_req and self._defer_n < DEFER_CHECKS
                  and self.turn_len >= DEFER_CHECK * (self._defer_n + 1)):
                self._defer_req = True
                self._defer_n += 1
                audio = np.concatenate(self.turn)
                if self.background:
                    with self._lock:
                        turn_id = self._turn_id
                    self._put(0, ("echo", turn_id, audio, None))
                else:
                    self._defer_text = self.transcribe(audio, quick=True)[0] or ""
        if self._vwait == "pending" and self.turn_len >= VOICE_CHECK:
            verdict, sim = self.voice.judge(np.concatenate(self.turn), learn=False)
            if verdict == "other":
                self._vwait = "other"                     # another voice: she goes on; decided again at its end
            else:
                self._vwait = None                        # the learned voice talks over her: a barge-in, now
                self._emit("speech_start", at=self._vwait_at, barge_in=True, turn=self._turn_seq)
        self._quiet = 0.0 if speech else self._quiet + dt   # real silence (trimmed off the end of the turn)
        mine = speech
        if (self.voice is not None and self.voice.learned and self._vwait is None and self._deferred is None):
            nf = len(self.turn)
            if nf - self._win_at >= WIN_HOP_F:
                verdict, _sim = self.voice.judge(np.concatenate(self.turn[max(0, nf - WIN_F):nf]), learn=False)
                if verdict == "other":
                    self._other_spans.append((self._win_at, nf))      # cut out before Whisper
                else:
                    self._had_mine = True
                self._now_other, self._win_at = verdict == "other", nf
            if self._now_other and self._had_mine and speech:
                # another voice talking after the person: like a pause of the person (a turn that is another voice
                # from its start runs to its end and is judged whole - in short pieces it could pass as "No.")
                mine = False
        if self._deferred is not None or self._vwait is not None:
            self.since_backchannel = 0.0                  # no nods while the turn is undecided / her own voice
        if self.turn_len >= self.HARD_MAX_TURN:
            self._finish(split=True)                      # no pause at all for 40 s: hand it over now
            return
        if self.turn_len >= self.MAX_TURN:
            self._over = True                             # long turn: end it at the next short pause, not mid-word
        if mine:
            if 0.25 <= self.silence <= 0.6 and self.turn_len > 5.0 and self.since_backchannel > 6.0:
                self._emit("backchannel")                 # F25 / F5: a nod during a long turn
                self.since_backchannel = 0.0
            self.silence = 0.0
            if self._spec is not None:                    # the person went on: the rest read "in case" is not the end
                self._dropped.add(self._spec[0])
                self._part_from, self._parts_n, self._spec = self._spec[1], self._parts_n - 1, None
            with self._lock:
                if self.pending_quick is not None:
                    self._turn_id += 1                    # the person went on: an outstanding check is stale
                self.pending_quick = None
            return
        self.silence += dt
        if self._over and self.silence >= self.SPLIT_PAUSE:
            # already silent for a normal end-of-turn pause (the end check was only waiting for the transcriber):
            # the person has finished - not a part that may go on
            self._finish(split=self.silence < self.end_pause)
            return
        if (self.background and self._vwait is None and self._deferred is None and self.silence >= PART_PAUSE
                and self.pending_quick is None and self._jobs.unfinished_tasks <= 1):
            # reading while the person talks (owner 2026-11-19: "Nancy takes time to process STT") - never a
            # backlog: each reading costs a full pass, short or long
            cut = len(self.turn) - int(self.silence / dt) // 2          # the middle of the pause
            whole = (cut - self._part_from) * dt
            spec = whole < PART_MIN
            idle = self._jobs.unfinished_tasks == 0
            # a kept part only while Whisper is idle; the rest "in case it is the end" may wait behind ONE reading
            # (else the separate end check + final reading would both wait behind it)
            if (not spec and idle) or (self.silence >= SPEC_PAUSE and whole >= 0.5):
                # a part of PART_MIN s or more: kept whatever follows. Shorter (spec): the rest of the turn, read in
                # case this pause is its end - thrown away if the person goes on. Either text is also this pause's
                # end-of-turn check (no separate check pass)
                part = self._speech_audio(self._part_from, cut, trim=False)
                with self._lock:
                    self.pending_quick = False
                    turn_id = self._turn_id
                self._part_seq += 1
                self._put(1, ("part", turn_id, part, (self._turn_seq, self._part_seq)))
                self._spec = (self._part_seq, self._part_from) if spec else None
                self._part_from, self._parts_n = cut, self._parts_n + 1
        if self.silence >= self.end_pause and self.pending_quick is None:
            self._quick(np.concatenate(self.turn))
        if self.pending_quick is False and self.silence >= self.hold_pause:
            self._finish()                                # the check is late: do not keep the person waiting
            return
        if self.pending_quick not in (None, False):
            words = re.sub(r"[\s.,!?;:।…-]+$", "", self.pending_quick or "")   # Whisper adds a full stop
            limit = self.hold_pause if HOLD_WORDS.search(words) else self.end_pause
            if self.silence >= limit:
                self._finish()

    def _finish(self, split=False):
        vwait, self._vwait = self._vwait, None
        if vwait is not None:
            audio = np.concatenate(self.turn)
            speech_part = audio[: len(audio) - self._cut(self.silence)]
            extra = (len(speech_part), self._cont, split, self._turn_seq, self._vwait_at, self._frame_at,
                     round(self.silence, 2))
            if split:
                self._split_until = self.t + self.CONTINUE_WINDOW
            self._over = self._cont = False
            with self._lock:
                self.state, self.turn, self.speech_frames, self.pending_quick = "idle", [], 0, None
                self._turn_id += 1
            if self.background:
                self._put(1, ("voicewait", self._turn_id, speech_part, extra))
            else:
                self._run_job("voicewait", self._turn_id, speech_part, extra)
            return
        deferred, self._deferred = self._deferred, None
        if deferred is not None:
            audio = np.concatenate(self.turn)
            speech_part = audio[: len(audio) - self._cut(self.silence)]
            start_at, end_at, silence = self._defer_at, self._frame_at, round(self.silence, 2)
            cont = self._cont
            self._over = self._cont = False
            with self._lock:
                self.state, self.turn, self.speech_frames, self.pending_quick = "idle", [], 0, None
                self._turn_id += 1
            extra = (len(speech_part), cont, split, self._turn_seq, start_at, end_at, silence, self.louder(),
                     list(self._turn_pow), self.margin_db())
            if self.background:
                self._put(1, ("deferred", self._turn_id, speech_part, extra))
            else:
                self._run_job("deferred", self._turn_id, speech_part, extra)
            return
        cont = self._cont
        if split:
            self._split_until = self.t + self.CONTINUE_WINDOW
        self._over = False
        self._cont = False
        # silence: how long the person had already been quiet when the turn was ended (the app works out when they
        # really stopped - a Stop pressed after that keeps the question)
        self._emit("speech_end", turn=self._turn_seq, split=split, continuation=cont, silence=round(self.silence, 2))
        if self._now_other:
            self._other_spans.append((self._win_at, len(self.turn)))   # since the last check: still the other voice
        speech_part = self._speech_audio()                # without the stretches in another voice
        rest = self._speech_audio(self._part_from) if self._parts_n else speech_part
        stopped = round(self._frame_at - self.silence, 3)  # when the person stopped talking (timing log)
        parted = self._parts_n > 0
        with self._lock:
            self.state, self.turn, self.speech_frames, self.pending_quick = "idle", [], 0, None
            self._turn_id += 1
        if self.background:
            self._put(1, ("final", self._turn_id, (rest, speech_part),
                          (len(speech_part), cont, split, self._turn_seq, stopped, parted)))
        else:
            qf, self._qfull = getattr(self, "_qfull", None), None
            res = qf[1] if (qf is not None and len(qf[0]) >= len(speech_part)
                            and np.array_equal(qf[0][:len(speech_part)], speech_part)) else self.transcribe(speech_part, quick=False)
            self._emit_utterance(res, len(speech_part), cont, split, self._turn_seq, audio=speech_part, stopped=stopped)

    def _cut(self, silence):
        """Samples trimmed off the end of a turn: its trailing silence, less pad_after s kept."""
        return max(0, int((silence - self.pad_after) * SR))

    def _new_turn_state(self):
        self._now_other, self._win_at, self._other_spans, self._quiet = False, 0, [], 0.0
        self._part_from, self._parts_n, self._spec, self._had_mine = 0, 0, None, False

    def _far(self):
        """A voice learned: the speech starting a turn is on average 15 dB quieter than the person - someone further
        away (per frame, a colleague's loud syllables come within ~11 dB). It starts no turn."""
        if self._my_level is None or self.voice is None or not self.voice.learned:
            return False
        n = min(self.speech_frames, 10)
        recent = self.turn[-n:] if n else []
        far = bool(recent) and float(np.mean([np.mean(np.asarray(f, np.float64) ** 2) for f in recent])) < \
            self._my_level * FAR
        if far:
            self.turn = self.turn[-self._lead:]           # keep only the lead-in while far voices go on
        return far

    def _speech_audio(self, start=0, end=None, trim=True):
        """The turn's audio from frame `start` (to frame `end`): the trailing pause trimmed (trim), the stretches in
        another voice cut out - unless they are half of it or more (then it is judged whole: a call for help too)."""
        audio = np.concatenate(self.turn) if self.turn else np.zeros(0, np.float32)
        hi = len(audio) - self._cut(self._quiet) if trim else (len(audio) if end is None else end * FRAME)
        lo = min(start * FRAME, max(hi, 0))
        keep = np.zeros(len(audio), bool)
        keep[lo:max(hi, lo)] = True
        if self._other_spans:
            mine = keep.copy()
            for a, b in self._other_spans:
                mine[a * FRAME:b * FRAME] = False
            # cut only a minority: a turn mostly in another voice is judged WHOLE (one 1.5 s window of a colleague
            # can score like the person; that second alone would be judged)
            if mine.any() and mine.sum() * 2 > keep.sum():
                keep = mine
        return audio[keep]

    def _joined(self, turn, rest):
        """A turn read in parts: the parts read while the person talked + the rest read now, joined."""
        parts = [(r, n) for k, r, n in self._part_res.pop(turn, []) if k not in self._dropped]
        if len(rest) >= 0.3 * SR:
            parts.append((self.transcribe(rest, quick=False), len(rest)))
        keep = [(r, n) for r, n in parts if (r[0] or "").strip() and not phantom(r[0], r[2])]
        if not keep:
            return ("", None, 0.0)
        conf = float(np.average([r[2] for r, _n in keep], weights=[n for _r, n in keep]))
        lang = max(keep, key=lambda k: k[1])[0][1]
        return (" ".join(r[0].strip() for r, _n in keep), lang, conf)

    def _other_voice(self, res, audio, parts=False):
        """One voice per session: True = this turn is another person's voice - not reported (a call for help always
        is, and never becomes the voice). Learns the voice from the session's first clear turn."""
        if self.voice is None or audio is None:
            return False
        text, _, conf = res
        text = (text or "").strip()
        if not text or re.fullmatch(r"[\W_]*", text) or (not parts and phantom(text, conf)):
            return False                                  # noise anyway: nothing to learn, nothing to judge
        keep = must_keep(text)
        loud, level = loudest(audio)
        try:
            # nothing learned yet: learn from the loudest part of the turn - the nearest talker (an office: the
            # first turn may carry colleagues' voices too)
            verdict, sim = self.voice.judge(audio if self.voice.learned else loud, confidence=conf, learn=not keep)
        except Exception as e:  # noqa: BLE001 - a failed voice check never loses a turn
            self.headset_notes.put(f"voice: check failed ({str(e)[:80]}) - turn kept")
            return False
        secs = round(len(audio) / SR, 1)
        if verdict in ("learned", "same") and level is not None and not keep:
            self._my_level = level if (verdict == "learned" or self._my_level is None) else \
                0.7 * self._my_level + 0.3 * level        # the person's loudness: quieter voices are further away
        if verdict == "learned":
            self.headset_notes.put(f"voice: learned the voice of the person talking ({secs} s, "
                                   f"from its loudest {len(loud) / SR:.1f} s)")
        elif verdict == "other":
            if keep:
                self.headset_notes.put(f"voice: another voice (similarity {sim:.2f}) - kept: a call for help")
                return False
            self.headset_notes.put(f"voice: another voice ignored (similarity {sim:.2f}, {secs} s)")
            return True
        return False

    def _emit_utterance(self, res, n_samples, continuation=False, split=False, turn=0, audio=None, stopped=None,
                        parts=False):
        text, lang, conf = res
        text = (text or "").strip()
        # parts: read in parts, each already through the phantom filter (joined, a real sentence said twice would
        # look like Whisper looping)
        if not text or re.fullmatch(r"[\W_]*", text) or (not parts and phantom(text, conf)):
            self._emit("noise", turn=turn)
            return
        if self._other_voice(res, audio, parts):
            self._emit("noise", turn=turn, other_voice=True)
            return
        self._emit("utterance", text=text, lang=lang, confident=bool(conf >= 0.5), confidence=round(conf, 2),
                   seconds=round(n_samples / SR, 2), continuation=continuation,
                   split=split, turn=turn, stopped=stopped)                       # split: the person may go on - the app holds this part


# ---------------------------------------------------------------- Whisper
def cuda_ready():
    """The graphics card can run Whisper: a CUDA device and NVIDIA's cuBLAS / cuDNN (pip nvidia-cublas-cu12,
    nvidia-cudnn-cu12) - their folders are put on the DLL search path here."""
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() < 1:
            return False
    except Exception:  # noqa: BLE001
        return False
    try:
        import glob
        import nvidia
        for base in nvidia.__path__:
            for d in glob.glob(os.path.join(base, "*", "bin")):
                if d not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(d)
    except Exception:  # noqa: BLE001 - the libraries may be on PATH already
        pass
    return True


# Whisper's well-known inventions from background sound / silence (the owner's recording: "Thank you." x3, "Thank you
# guys", "We will see you guys in the next video") - only when Whisper itself was unsure; a clearly heard "Thank you"
# is a real thank-you
PHANTOMS = re.compile(r"^\W*(?:thank\s*you|thanks)(?:\s+(?:so|very)\s+much|\s+guys|\s+for\s+watching|"
                      r"\s+everyone)?\W*$|see\s+you\s+(?:guys\s+)?in\s+the\s+next\s+(?:video|one)|"
                      r"(?:please\s+)?(?:like\s+and\s+)?subscribe|^\W*(?:you|bye|okay|hmm+|uh+|um+)\W*$|"
                      r"^\W*(?:धन्यवाद|शुक्रिया)\W*$|amara\.org|subtitles?\s+by", re.I)
PHANTOM_CONF = 0.45           # below this, a known phantom phrase is noise
LOOP_RATIO = 2.4              # Whisper's compression ratio above this = repeating itself (its own fallback limit)
HINT_WORDS = set()            # the vocabulary hints' words (Transcriber.set_hints): written back on noise = noise
EXTRA_FROM = 0.25             # retry / split only for a real-looking unsure turn - below this it is noise (each extra
#                               pass on background sound delayed the person's next sentence in the owner's test)
MAX_NEW_TOKENS = 400          # Whisper reads at most 448 tokens: hints (if any) + this must fit
# tokens Whisper may write per second of speech (a bound against looping): English ~3 words/s ~ 4-5 tokens each word
# at most; Devanagari needs 3-4x as many tokens per word - 15 cut Hindi mid-word ("अपॉइटमे", 2026-11-20 benchmark)
TOKENS_PER_SEC = {"en": 15}
SWITCH_PROB = 0.6             # a detected language this likely replaces the last one (a switch of language)
SLOW_PASS = 5.0               # graphics card too slow: the median of the last 5 full readings takes longer (s) ...
#                               (measured 2026-11-18 while she renders and answers: median 2.0-2.6 s, longest 4.2 s)
SLOW_PER_SEC = 0.1            # ... + this much per second of speech (Whisper reads a 30 s window: time ~ fixed)
CARD_RETRY = (120, 240, 480, 600)   # on the CPU after a slow / failed card: try the card again after these (s)
STAT_EVERY = 60.0             # the log gets the readings' times once a minute (when there were any)
NOISE_CONF = 0.3              # below this, anything short (< 8 words) is noise - the owner's speech scored 0.48-0.96


def looping(text):
    """The same pair of DIFFERENT words three times or more ("बारे में बारे में बारे में") - Whisper stuck on noise.
    One word repeated ("Help! Help! Help!", "no no no", "very very very") is how people speak under stress (review 46)."""
    w = re.findall(r"\w+", (text or "").lower())
    pairs = [(w[i], w[i + 1]) for i in range(len(w) - 1) if w[i] != w[i + 1]]
    return any(pairs.count(p) >= 3 for p in set(pairs))


# a cry for help is never noise, however unsure Whisper was (review 46)
HELP_WORDS = re.compile(r"\b(?:help|helps|bachao|bachaao|madad|ambulance|doctor|stop|emergency|police|hurts?|"
                        r"hurting|pain|painful|dizzy|bleeding|fell|fallen|vomit\w*|dard|chakkar|ulti)\b|"
                        r"बचाओ|बचाइए|मदद|एम्बुलेंस|डॉक्टर|रुको|दर्द|चक्कर|उल्टी|गिर", re.I)


def must_keep(text):
    """An emergency (safety.py) or a call for help: always reaches the app."""
    if HELP_WORDS.search(text or ""):
        return True
    try:
        import safety
        return safety.emergency_kind(text) is not None
    except Exception:  # noqa: BLE001
        return False


VOICE_CHECK = 0.8             # one voice per session: over Nancy, a turn's voice is checked after this many seconds
WIN_HOP_F = int(1.0 * SR / FRAME)   # ... and during every turn each second, on its last WIN_F frames (1.5 s)
WIN_F = int(1.5 * SR / FRAME)
FAR = 10 ** (-15 / 10)        # a voice 15 dB quieter than the person's is someone further away: not speech
PART_MIN = 4.0                # a turn is read in parts of at least this many seconds, cut at a pause of ...
PART_PAUSE = 0.3              # ... this long (seconds)
SPEC_PAUSE = 0.45             # a shorter turn is read whole at a pause this long, in case it is the end (end: 0.75 s)


def loudest(audio):
    """(the frames within 15 dB of the turn's loudest, the turn's loud level) - the nearest talker's part of a turn."""
    a = np.asarray(audio, np.float64)
    n = len(a) // FRAME
    if n == 0:
        return np.asarray(audio, np.float32), None
    frames = a[: n * FRAME].reshape(n, FRAME)
    pw = np.mean(frames ** 2, axis=1)
    top = np.percentile(pw, 90)
    if top <= 0:
        return np.asarray(audio, np.float32), None
    sel = pw >= top * FAR
    # the person's level: their typical LOUD quarter-second (90th percentile of 10-frame means) - compared with the
    # mean of the 10 frames that would start a turn (a median of single frames sat ~7 dB below the peaks)
    roll = np.convolve(pw, np.ones(10) / 10, "valid") if n >= 10 else pw
    return frames[sel].reshape(-1).astype(np.float32), float(np.percentile(roll, 90))
LEAK_MIN = 25                 # speech-like frames of her leak heard before its level counts (~0.8 s)
LOUDER = 10.0                 # 10 dB louder than her leak = the wearer's own voice
DEFER_CHECK = 1.0             # headset: seconds of speech heard while she speaks before it is checked against her words
DEFER_CHECKS = 4              # ... re-checked each further second up to this often (only to barge in EARLIER)
ECHO_MATCH = 0.6              # this share of the heard WORD PAIRS in her reply = her own voice


def _words(t):
    return re.findall(r"\w+", (t or "").lower())


def echo_verdict(text, her_text):
    """Is this heard text Nancy's own voice leaking from a headset's earcups (QA 47 / review 47)?
    -> "hers" | "person" | "unsure". Matched by WORD PAIRS IN ORDER against what she is saying in this reply - single
    common words ("is", "it", "can", "you", "मुझे") prove nothing. Empty / unclear text is never hers."""
    words, hers = _words(text), _words(her_text)
    if not words:
        return "unsure"                                   # nothing understood (a breath, the start of a word)
    if len(words) < 3:
        if must_keep(text):
            return "person"                               # "help me", "stop" - never taken for her voice
        # a 1-2 word turn is hers only when it occurs word for word in her reply ("Hmm.", "Good question.")
        n = len(words)
        return "hers" if any(hers[k:k + n] == words for k in range(len(hers) - n + 1)) else "unsure"
    her_pairs = set(zip(hers, hers[1:]))
    pairs = list(zip(words, words[1:]))
    share = sum(p in her_pairs for p in pairs) / len(pairs)
    if must_keep(text):                                   # a call for help must be hers almost word for word
        return "hers" if len(words) >= 4 and share >= 0.9 else "person"
    if (text or "").rstrip().endswith(("?", "？")):        # a question (review 48: "No more than 4 g in a day?")
        return "hers" if share >= 0.9 else "person"
    return "hers" if share >= ECHO_MATCH else "person"


def is_echo(text, her_text):
    return echo_verdict(text, her_text) == "hers"


def phantom(text, conf):
    """True when the text is most likely Whisper inventing words from noise, not the person."""
    said = set(re.findall(r"\w+", (text or "").lower()))
    if HINT_WORDS and conf < 0.5 and len(said) >= 2 and said <= HINT_WORDS:
        return True                                   # the hints written back on unclear sound
    if must_keep(text):
        return False
    if looping(text):                                 # (the owner's test: a loop scored 0.62)
        return True
    if conf < PHANTOM_CONF and PHANTOMS.search(text or ""):
        return True
    if conf < 0.2 or (conf < NOISE_CONF and len((text or "").split()) < 8):    # < 0.2: noise whatever its length
        return True
    return False


class Transcriber:
    """Whisper on the CPU. languages: what people speak (bridge_config "listening" -> "languages"); Whisper then only
    chooses among these - left to itself it took the C270's English for Malayalam. [] = any language.
    Measured on this PC with Nancy running (Kokoro voices through a simulated webcam mic): small, 6 threads 3.8 s per
    short question, 12 threads 3.05 s, the same words; medium 8.9 s (better Hindi, too slow to talk to)."""

    # owner 2026-11-17 "my voice should get captured properly" - each measured on the owner's own recording through
    # this listener (docs/Hardware_Checks.md "Recognition"). Each can be switched off (tests / A-B).
    # NO expected words (owner 2026-11-19: "Don't make absurd hints, capture the real voice - remove all hint words").
    # On unclear sound Whisper wrote the hint words themselves ("Yes, doctor." for "Hello"; the list echoed back).
    # Measured without them (Whisper medium, 8 health sentences, some with office talk under them): word errors the
    # same, 2/53 with and without. A list can still be passed for tests (prompts=...).
    PROMPTS = {}
    use_prompts = False
    # owner brief 2026-11-20 "English-first": english = read in English only; english_first = English first, the
    # other language only when a detection says so / the English reading is unsure; auto = the last clear turn's
    # language first (as before 2026-11-20). bridge_config "listening": "stt_language_mode"
    mode = "english_first"
    hotwords = None        # vocabulary hints (bridge_config "stt_hints"; OFF unless listed - set_hints)
    diag = True            # one log line per reading: language, timing, Whisper's quality numbers (never the words)
    use_gain = True        # quiet speech raised to a steady level before Whisper (like Chrome's automatic gain)
    use_retry = True       # an unsure turn is tried in the other allowed language too; the surer result wins
    use_split = True       # ... and split at its own pauses, each part in its own language (Hindi + English in one turn)
    use_last_lang = True   # the last clear turn's language is used without a detection (re-detected when unsure)

    def __init__(self, model="small", threads=12, languages=("en", "hi"), prompts=None, device="cpu", cpu_model=None):
        from faster_whisper import WhisperModel
        self.languages = [str(x).lower() for x in (languages or [])]
        if prompts is not None:
            self.PROMPTS, self.use_prompts = dict(prompts), True
        self.device = "cpu"
        self.threads, self.cpu_model = int(threads), cpu_model or model
        self.notes, self.ratios = [], []
        self.card_m, self.cpu_m, self.card_at, self.card_tries = None, None, None, 0
        self.passes, self.stat_t = [], time.time()
        self._stat_lock = threading.Lock()                # passes: the speech thread adds, the bridge thread takes
        if device in ("cuda", "auto") and cuda_ready():
            try:                                          # the graphics card (owner 2026-11-17, step 4)
                self.m = self.card_m = WhisperModel(model, device="cuda", compute_type="int8_float16",
                                                    download_root=os.path.join(HERE, "stt_models"))
                self.device = "cuda"
                return
            except Exception:  # noqa: BLE001 - no usable card / libraries: the CPU, as before
                pass
        self.m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=int(threads),
                              download_root=os.path.join(HERE, "stt_models"))

    def set_hints(self, terms):
        """Vocabulary hints for English readings (faster-whisper hotwords). A call-for-help word is never a hint (it is
        never dropped as noise - "doctor" as a hint made "Yes, doctor." of "Hello", 2026-11-19). -> (kept, refused)"""
        terms = [str(t).strip() for t in (terms or []) if str(t).strip()]
        kept = [t for t in terms if not must_keep(t)]
        refused = [t for t in terms if must_keep(t)]
        self.hotwords = ", ".join(kept) or None
        HINT_WORDS.clear()
        HINT_WORDS.update(w for t in kept for w in re.findall(r"\w+", t.lower()))
        return kept, refused

    def _note(self, msg):
        with self._stats():
            self.notes = getattr(self, "notes", []) + [msg]

    def language(self, audio):
        """The most likely of the allowed languages (None = let Whisper decide: no list, or detection failed)."""
        ranked = self.languages_ranked(audio)
        return ranked[0] if ranked else None

    def languages_ranked(self, audio):
        """The allowed languages, likeliest first ([] = let Whisper decide)."""
        if len(self.languages) == 1:
            return list(self.languages)
        if not self.languages:
            return []
        try:
            _lang, _p, probs = self.m.detect_language(audio)
            ok = sorted(((p, lang) for lang, p in probs if lang in self.languages), reverse=True)
            return [lang for _p, lang in ok]
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def level(audio):
        """Automatic gain: speech brought to a steady level (the loudest part to ~0.5), at most 20x - pure quiet is
        left alone."""
        peak = float(np.percentile(np.abs(audio), 99.5)) if len(audio) else 0.0
        if peak < 1e-3:
            return audio
        return (audio * min(20.0, 0.5 / peak)).astype(np.float32)

    def take_notes(self):
        """What happened since the last call (the bridge logs it); once a minute with readings, how long they took."""
        with self._stats():
            passes = getattr(self, "passes", [])
            due = passes and time.time() - getattr(self, "stat_t", 0.0) >= STAT_EVERY
            if due:
                self.passes, self.stat_t = [], time.time()
        if due:
            took = sorted(t for _d, _s, t in passes)
            secs = sorted(s for _d, s, _t in passes)
            where = sorted({d for d, _s, _t in passes})
            self.notes = getattr(self, "notes", []) + [
                f"speech recognition: {len(passes)} readings on the {'/'.join(where)} in the last minute, median "
                f"{took[len(took) // 2]:.1f} s (longest {took[-1]:.1f} s) for {secs[len(secs) // 2]:.1f} s of speech"]
        with self._stats():
            notes, self.notes = getattr(self, "notes", []), []
        return notes

    def _detector(self):
        """A small Whisper on the CPU for language detection only - when the main one runs on the graphics card (so
        both work at the same time). None on the CPU path (there the main model detects first, as before)."""
        if getattr(self, "device", "cpu") != "cuda":
            return None
        if getattr(self, "det_model", None) is None:
            try:
                from faster_whisper import WhisperModel
                self.det_model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=4,
                                              download_root=os.path.join(HERE, "stt_models"))
            except Exception:  # noqa: BLE001
                self.det_model = False
        return self.det_model or None

    def _detect_with(self, model, audio):
        """[(language, probability)] among the allowed ones, likeliest first."""
        try:
            _l, _p, probs = model.detect_language(audio)
            return sorted(((lang, p) for lang, p in probs if lang in self.languages), key=lambda x: -x[1])
        except Exception:  # noqa: BLE001
            return []

    def _to_cpu(self, why):
        """The graphics card failed or is too slow (it also renders Nancy): Whisper small on the CPU as a STOP-GAP -
        the card's model stays loaded and is tried again after CARD_RETRY s (docs/Listening_Rules.md "Hearing
        reliability"; 44 % word errors on the CPU vs 3 % on the card for the owner's voice)."""
        if getattr(self, "cpu_m", None) is None:
            from faster_whisper import WhisperModel
            self.cpu_m = WhisperModel(self.cpu_model, device="cpu", compute_type="int8", cpu_threads=self.threads,
                                      download_root=os.path.join(HERE, "stt_models"))
        self.m, self.device = self.cpu_m, "cpu"
        tries = getattr(self, "card_tries", 0)
        wait = CARD_RETRY[min(tries, len(CARD_RETRY) - 1)]
        self.card_at = time.time() + wait if getattr(self, "card_m", None) is not None else None
        self.card_tries, self.ratios = tries + 1, []
        self.notes = getattr(self, "notes", []) + [f"speech recognition moved to Whisper {self.cpu_model} on the CPU "
                                                   f"({why})" + (f" - the graphics card is tried again in {wait // 60} "
                                                                 f"min" if self.card_at else "")]

    def _stats(self):
        if getattr(self, "_stat_lock", None) is None:     # (tests build a Transcriber without __init__)
            self._stat_lock = threading.Lock()
        return self._stat_lock

    def _add_pass(self, where, secs, took):
        with self._stats():
            self.passes = getattr(self, "passes", []) + [(where, secs, took)]

    def _back_to_card(self):
        """The stop-gap is over: the graphics card again (its model was kept loaded)."""
        self.m, self.device, self.card_at, self.ratios = self.card_m, "cuda", None, []
        self.notes = getattr(self, "notes", []) + ["speech recognition back on the graphics card (Whisper medium)"]

    def _once(self, audio, lang, quick):
        if getattr(self, "device", "cpu") != "cuda" and getattr(self, "card_at", None) and not quick \
                and time.time() >= self.card_at:
            self._back_to_card()                          # a full reading tries the card again
        t = time.time()
        if getattr(self, "device", "cpu") != "cuda":
            res = self._decode(audio, lang, quick)
            if not quick:
                self._add_pass("CPU", len(audio) / SR, time.time() - t)
            return res
        try:
            res = self._decode(audio, lang, quick)
        except Exception as e:  # noqa: BLE001 - out of graphics memory, driver trouble -> the CPU
            if not re.search(r"cuda|cublas|cudnn|memory|device|driver", str(e), re.I):
                raise                                         # not the card (a real bug): never hidden by a switch
            self._to_cpu(f"the graphics card failed: {type(e).__name__}")
            return self._decode(audio, lang, quick)
        took, secs = time.time() - t, len(audio) / SR
        if not quick:
            self._add_pass("graphics card", secs, took)
            # judged on how LONG a reading takes (a person waits for it), not per second of speech: Whisper reads
            # a 30 s window, so a short turn costs about as much as a long one
            self.ratios = (getattr(self, "ratios", []) + [took - SLOW_PER_SEC * secs])[-5:]
            if len(self.ratios) == 5 and float(np.median(self.ratios)) > SLOW_PASS:
                self._to_cpu(f"the graphics card is too busy: {took:.1f} s for {secs:.1f} s of speech, median of 5 "
                             f"above {SLOW_PASS:.0f} s")
            elif len(self.ratios) == 5:
                self.card_tries = 0                       # the card is fine again: the next stop-gap is short
        return res

    def _decode(self, audio, lang, quick):
        prompt = self.PROMPTS.get(lang) if (self.use_prompts and lang and not quick) else None
        hot = self.hotwords if (getattr(self, "hotwords", None) and lang == "en" and not quick) else None
        # bounded (the owner's live test): on noise Whisper looped ("बारे में बारे में ...") and, by default, re-decoded
        # at up to 6 temperatures until its length limit - 40-60 s for one turn. One decoding, at most as many words
        # as a person could say in this much audio.
        secs = len(audio) / SR
        segs, info = self.m.transcribe(audio, beam_size=1 if quick else 3, vad_filter=False,
                                       condition_on_previous_text=False, without_timestamps=True,
                                       language=lang, initial_prompt=prompt, temperature=0.0, hotwords=hot,
                                       max_new_tokens=int(min(MAX_NEW_TOKENS, 20 + TOKENS_PER_SEC.get(lang, 45) * secs)))
        segs = list(segs)
        text = " ".join(s.text.strip() for s in segs)
        if not segs:
            return "", info.language, 0.0
        lp = sum(s.avg_logprob for s in segs) / len(segs)
        ns = max(s.no_speech_prob for s in segs)
        cr = max(getattr(s, "compression_ratio", 0.0) or 0.0 for s in segs)
        conf = float(np.clip((lp + 1.2) / 0.9, 0, 1) * (1 - ns))   # ~1 = clearly heard, < 0.5 = unsure
        if cr > LOOP_RATIO:
            conf = 0.0                                    # Whisper repeating itself (its own fallback limit): noise
        self._last = {"logprob": lp, "no_speech": ns, "compression": cr}
        return text, info.language, conf

    def __call__(self, audio, quick=False):
        audio = audio.astype(np.float32)
        if self.use_gain:
            audio = self.level(audio)
        # the owner's live test: a language detection (a full 30 s encoder pass, ~1.2 s on the busy card) on every
        # turn AND every quick pause check made Nancy slow. The language of the last clearly heard turn is used; a
        # real detection only when that reading comes out unsure (a switch of language does)
        t_call = time.time()
        mode = getattr(self, "mode", "auto")
        english_only = mode == "english" and (not self.languages or "en" in self.languages)
        last = getattr(self, "last_lang", None)
        if mode == "english_first" and "en" in self.languages:
            last = "en"                                   # English is the main language: read in it first
        detector = self._detector() if (self.use_last_lang and len(self.languages) > 1 and not english_only) else None
        path = ""
        # UAV-033 (website workers, CPU): a language check is a full extra encoder pass (~1 s on the CPU). Read in
        # English first; when that reading is clearly sure, skip the check. Otherwise the normal path runs and reuses
        # this English reading (no second English pass).
        fast = getattr(self, "fast_en", 0.0)
        if getattr(self, "fast_en_fn", None):              # the bridge decides per turn (e.g. only in English sessions)
            fast = self.fast_en_fn()
        memo = {}
        once = type(self)._once.__get__(self)       # the class method (never a previous call's wrapper)
        self._once = lambda a, lang, q=False: memo[lang] if (lang in memo and not q) else memo.setdefault(lang, once(a, lang, q))
        try:
            first = self._once(audio, "en", quick) if (fast and mode == "english_first" and "en" in self.languages
                                                       and not quick and not english_only) else None
        except Exception:
            first = None
        if first is not None and first[2] >= fast and not _DEVANAGARI_RE.search(first[0] or ""):
            ranked = ["en"] + [lang for lang in self.languages if lang != "en"]
            best = first
            path = "read in en (sure - no language check)"
        elif english_only:
            ranked = ["en"]
            best = self._once(audio, "en", quick)
            path = "English only"
        elif detector is not None and last in self.languages:
            # the graphics card reads the turn in the last clear language WHILE a small Whisper on the CPU detects
            # its language (no added delay). Told to expect English, Whisper TRANSLATES Hindi confidently (real
            # test: "मुझे अच्छी नींद ..." -> "What should I do for a good sleep?") - so a confident detection of
            # another language always wins, whatever the first reading's confidence.
            ranked = [last] + [lang for lang in self.languages if lang != last]
            found = {}
            th = None
            if not quick:
                th = threading.Thread(target=lambda: found.update(r=self._detect_with(detector, audio)), daemon=True)
                th.start()
            best = self._once(audio, last, quick)
            if th is not None:
                th.join(10)
                det = found.get("r") or []
                if det and det[0][0] != last and det[0][1] >= SWITCH_PROB:
                    ranked = [lang for lang, _p in det]
                    best = self._once(audio, det[0][0], quick)
                    path = f"read in {last}, detected {det[0][0]} {det[0][1]:.2f} - read again"
                else:
                    path = f"read in {last}" + (f", detected {det[0][0]} {det[0][1]:.2f}" if det else "")
        else:
            ranked = self.languages_ranked(audio)
            best = self._once(audio, ranked[0] if ranked else None, quick)
            path = f"detected {ranked[0] if ranked else 'any'} first"
        if self.use_retry and not quick and EXTRA_FROM <= best[2] < 0.5 and len(ranked) > 1:
            other = self._once(audio, ranked[1], quick)       # e.g. an English sentence taken for Hindi
            path += f"; unsure - also read in {ranked[1]}"
            if other[2] > best[2]:
                best = other
        # only when the whole turn was unsure: every part costs a language detection (a full encoder pass) - the
        # owner's live test: always splitting made one turn cost 5 detections, 6.3 s on the busy graphics card
        if self.use_split and not quick and len(self.languages) > 1 and not english_only and \
                EXTRA_FROM <= best[2] < 0.6:
            parts = self.split_at_pauses(audio)
            if len(parts) > 1:                                # "मुझे अच्छी नींद ... ? Please remind me ..."
                langs = [(self.languages_ranked(p) or [None])[0] for p in parts]
                if True:
                    res = [self._once(p, lg, quick) for p, lg in zip(parts, langs)]
                    keep = [(r, len(p)) for r, p in zip(res, parts) if r[0].strip() and not phantom(r[0], r[2])]
                    if keep:
                        conf = float(np.average([r[2] for r, _n in keep], weights=[n for _r, n in keep]))
                        if len(set(langs)) > 1 or conf > best[2]:
                            ls = [r[1] for r, _n in keep]
                            best = (" ".join(r[0].strip() for r, _n in keep), max(set(ls), key=ls.count), conf)
        if not quick and best[2] >= 0.5 and best[1] in self.languages:
            self.last_lang = best[1]                          # the language this conversation is in now
        if not quick and getattr(self, "diag", False):
            q = getattr(self, "_last", {}) or {}
            self._note(f"speech recognition: {best[1] or '?'} ({path or mode}), {len(audio) / SR:.1f} s of audio read "
                       f"in {time.time() - t_call:.1f} s, confidence {best[2]:.2f}, log-prob "
                       f"{q.get('logprob', 0):.2f}, no-speech {q.get('no_speech', 0):.2f}, compression "
                       f"{q.get('compression', 0):.1f}")
        self.__dict__.pop("_once", None)        # UAV-033: per-call reuse ends here
        return best

    @staticmethod
    def split_at_pauses(audio, pause=0.35, min_part=1.0):
        """The turn cut at its own pauses (>= `pause` s clearly quieter than its speech); parts shorter than
        `min_part` s are joined to their neighbour."""
        f = 320                                               # 20 ms
        lv = np.array([np.sqrt(np.mean(audio[i:i + f] ** 2)) for i in range(0, len(audio) - f + 1, f)])
        if len(lv) < 10:
            return [audio]
        thr = max(0.15 * np.percentile(lv, 90), 2.5 * np.percentile(lv, 10))
        quiet, cuts, run = lv < thr, [], 0
        for k, q in enumerate(quiet):
            run = run + 1 if q else 0
            if run == int(round(pause * SR / f)):            # the pause just became long enough (no float ==)
                cuts.append((k - run // 2) * f)               # the middle of the pause so far
        bounds = [0] + cuts + [len(audio)]
        parts, start = [], 0
        for b in bounds[1:]:
            if (b - start) / SR >= min_part or b == len(audio):
                parts.append(audio[start:b])
                start = b
        if len(parts) > 1 and len(parts[-1]) / SR < min_part:
            last = parts.pop()                                # (popped first: then it joins the new last part)
            parts[-1] = np.concatenate([parts[-1], last])
        return parts


# ---------------------------------------------------------------- test input (no hardware): a WAV as the "microphone"
class FileInput:
    """NANCY_MIC_TEST=<wav> : plays the file into the listener in real time, as if spoken into a microphone, after
    NANCY_MIC_TEST_DELAY seconds (default 20) and only while the listener is enabled (a session is active)."""

    def __init__(self, listener, path, delay=20.0):
        self.listener, self.path, self.delay = listener, path, delay
        self.error = None
        self.enabled = False
        self.running = False

    def available(self):
        return os.path.exists(self.path)

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _run(self):
        import wave
        with wave.open(self.path, "rb") as w:
            sr = w.getframerate()
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        if sr != SR:
            x = np.interp(np.arange(0, len(x) / sr, 1 / SR), np.arange(len(x)) / sr, x).astype(np.float32)
        x = np.concatenate([x, np.zeros(3 * SR, np.float32)])
        while self.running:
            # plays once per session, from the start: NANCY_MIC_TEST_DELAY s after the microphone is switched on (a
            # session starts); switched off -> the recording stops, and the next session plays it from the start
            # again (like a person talking into a real microphone in each session)
            while self.running and not self.enabled:
                time.sleep(0.1)
            t_end = time.time() + self.delay
            while self.running and self.enabled and time.time() < t_end:
                time.sleep(0.1)
            if not (self.running and self.enabled):
                continue
            t0 = time.time()
            for i in range(0, len(x) - FRAME, FRAME):
                if not (self.running and self.enabled):
                    break                                 # session ended mid-recording: not resumed later
                while time.time() < t0 + i / SR:
                    time.sleep(0.002)
                self.listener.feed(x[i:i + FRAME] + np.random.normal(0, 2e-4, FRAME).astype(np.float32),
                                   np.zeros(FRAME, np.float32), captured_at=t0 + (i + FRAME) / SR)
            # after the recording: keep sending quiet room noise while the microphone is on, like a real one
            # (the end of a turn is measured on the frames that follow the speech)
            t1 = time.time()
            n = 0
            while self.running and self.enabled:
                while time.time() < t1 + n * FRAME / SR:
                    time.sleep(0.002)
                self.listener.feed(np.random.normal(0, 2e-4, FRAME).astype(np.float32), np.zeros(FRAME, np.float32),
                                   captured_at=t1 + (n + 1) * FRAME / SR)
                n += 1


class StreamInput:
    """UAV-005 (--web-worker): audio from the website user's browser, pushed as 16 kHz mono PCM16 by the web backend.
    Same interface as FileInput/LiveInput. The browser does its own echo cancellation, so the reference is silent."""

    def __init__(self, listener):
        self.listener = listener
        self.error = None
        self.enabled = False
        self.running = False
        self._rest = np.zeros(0, np.float32)
        self._lock = threading.Lock()

    def available(self):
        return True

    def start(self):
        self.running = True
        return True

    def push(self, pcm16: bytes):
        x = np.frombuffer(pcm16[: len(pcm16) // 2 * 2], np.int16).astype(np.float32) / 32768
        with self._lock:
            if not (self.running and self.enabled and self.listener is not None):
                self._rest = np.zeros(0, np.float32)
                return
            x = np.concatenate([self._rest, x])
            n = len(x) // FRAME * FRAME
            now = time.time()
            for i in range(0, n, FRAME):
                self.listener.feed(x[i:i + FRAME], np.zeros(FRAME, np.float32), captured_at=now - (n - i - FRAME) / SR)
            self._rest = x[n:]


# ---------------------------------------------------------------- live capture (soundcard)
NO_ECHO_NOTE = "no echo cancellation: the speaker could not be listened to - use headphones, or Nancy may hear herself"
# Bluetooth headsets 2026-11-17: soundcard warns once per lost stretch of audio ("data discontinuity") - thousands of
# log lines in one session. They are counted (gaps_taken() -> the bridge logs a total at most once a minute).
_GAPS = [0]
_show_warning = warnings.showwarning


def _count_gaps(message, category, filename, lineno, file=None, line=None):
    if "data discontinuity" in str(message):
        _GAPS[0] += 1
        return
    _show_warning(message, category, filename, lineno, file, line)


warnings.showwarning = _count_gaps
warnings.filterwarnings("always", message="data discontinuity")


def gaps_taken():
    """How many audio gaps soundcard reported since the last call."""
    n, _GAPS[0] = _GAPS[0], 0
    return n


def same_device(mic_name, speaker_name):
    """True when the microphone and the speaker are one device - a Bluetooth headset ("Headset (Rockerz 558)" +
    "Headphones (Rockerz 558)", also "... Hands-Free"): the name in brackets is the same."""
    def inner(n):
        m = re.search(r"\(([^()]*)\)\s*$", (n or "").strip())
        return re.sub(r"\s*hands-?free\s*$", "", m.group(1), flags=re.I).strip().lower() if m else ""
    a, b = inner(mic_name), inner(speaker_name)
    return bool(a) and a == b


RETRY_LOOPBACK_FRAMES = int(10 * SR / FRAME)
NOISE_RISE = 1.05                               # the room-noise level rises at most 5 % per frame
NOISE_MIN = 1e-7                                # ... and never falls below this (a quiet room is ~1e-7 - 1e-6)
CLEAR_PROB, CLEAR_LOUD = 0.4, 100.0             # while she is silent: >= 20 dB over the room counts from VAD 0.4
LOST_WINDOW = 60.0                              # lost sound is measured per this many seconds of a session
ALL_FAILED_RETRY = 5.0                          # every microphone failed: all are tried again after this (s)
DEVICE_CHECK_FRAMES = int(5 * SR / FRAME)       # the device list is checked every 5 s (a headset connected / gone)
SILENT_SECONDS = 5.0                            # only exact zeros this long = a stuck / muted microphone
RETRY_DEAD_SECONDS = 60.0                       # a silent microphone gets another chance after a minute
HEADSET_WORDS = re.compile(r"head\s*set|hands-?free|head\s*phone|ear\s*buds?|\bbuds\b|airpods|earphone", re.I)   # QA 43: without an echo reference, try the speaker again every 10 s


class _SdRecorder:
    """The default microphone through sounddevice (PortAudio), for a device soundcard cannot open. Same interface as
    a soundcard recorder: record(numframes) -> (numframes, 1) float32 at SR, blocking until the audio is there.

    Opened at the device's OWN rate through WASAPI (the C270: 48 kHz; any rate, also 44.1 kHz) and converted to SR here:
    a low-pass filter at the device rate, then the SR samples are read off it (exact samples for 48 kHz, interpolated
    for 44.1 kHz). Letting Windows' MME convert 44.1 kHz -> 16 kHz garbled speech (energy folded into 4-8 kHz; Whisper
    heard nonsense and got stuck on it for 30+ s) and dropped blocks. latency="high": no dropped blocks when busy."""

    TAPS = 97

    def __init__(self, name=""):
        self.name = (name or "").strip()                    # part of the chosen microphone's name ("" = default)

    def _device(self, sd):
        """(device index, rate, channels): the WASAPI device of the chosen microphone (else of the default input),
        else (None, SR, 1) - the default device at SR, as before (no WASAPI on this PC)."""
        try:
            apis = sd.query_hostapis()
            devs = list(sd.query_devices())
            wants = [self.name.lower()] if self.name else []
            wants.append(sd.query_devices(kind="input")["name"][:28].lower())     # else the default's
            # the chosen one through WASAPI, else the chosen one through any other driver (review 27: some exist only
            # under MME - opened at its OWN rate, converted here, so never garbled), else the default's WASAPI device
            tries = [(w, True) for w in wants[:1]] + ([(wants[0], False)] if self.name else []) + \
                [(w, True) for w in wants[1:]]
            for want, wasapi in tries:
                for i, d in enumerate(devs):
                    api = apis[d["hostapi"]]["name"]
                    if ("WASAPI" in api) == wasapi and d["max_input_channels"] > 0 and want in d["name"].lower():
                        self.found = not self.name or want == wants[0]
                        return i, int(d["default_samplerate"]), min(2, d["max_input_channels"])
        except Exception:  # noqa: BLE001
            pass
        return None, SR, 1

    def _setup(self, rate):
        self.rate = rate
        self.step = rate / SR                                 # device samples per output sample
        n = np.arange(self.TAPS) - (self.TAPS - 1) / 2
        fc = min(0.5, 0.45 * SR / rate)                       # cut-off: 7.2 kHz for 16 kHz output
        h = 2 * fc * np.sinc(2 * fc * n) * np.hamming(self.TAPS) if rate != SR else (n == 0).astype(float)
        self.h = (h / h.sum()).astype(np.float32)
        self.hist = np.zeros(self.TAPS - 1, np.float32)       # filter state across blocks
        self.last = 0.0                                       # the previous block's last filtered sample
        self.phase = 0.0                                      # position of the next output sample in this block
        self.out = np.zeros(0, np.float32)

    def __enter__(self):
        import sounddevice as sd
        self.found = not self.name                            # did the chosen microphone's name match? (_device)
        dev, rate, ch = self._device(sd)
        try:
            self.dev_name = sd.query_devices(dev if dev is not None else sd.default.device[0])["name"]
        except Exception:  # noqa: BLE001
            self.dev_name = ""
        try:
            self.stream = sd.InputStream(device=dev, samplerate=rate, channels=ch, blocksize=int(FRAME * rate / SR),
                                         dtype="float32", latency="high")
        except Exception:  # noqa: BLE001
            if dev is None:
                raise
            rate = SR                                         # the WASAPI twin would not open: the default device
            self.stream = sd.InputStream(samplerate=SR, channels=1, blocksize=FRAME, dtype="float32", latency="high")
        self._setup(rate)
        self.channels = int(getattr(self.stream, "channels", 1) or 1)
        self.stream.start()
        return self

    def __exit__(self, *a):
        self.stream.stop()
        self.stream.close()
        return False

    def _convert(self, x):
        """Device-rate block -> SR samples (appended to self.out); state carries over, so blocks join seamlessly."""
        if self.rate == SR:                                   # already SR: as it comes
            self.out = np.concatenate([self.out, x.astype(np.float32)])
            return
        buf = np.concatenate([self.hist, x])
        self.hist = buf[len(buf) - (self.TAPS - 1):]
        y = np.convolve(buf, self.h, mode="valid")            # filtered, len(x)
        pos = np.arange(self.phase, len(y) - 1 + 1e-9, self.step)   # >= -1: -1 is the previous block's last sample
        z = np.concatenate([[self.last], y])
        self.out = np.concatenate([self.out, np.interp(pos + 1, np.arange(len(z)), z).astype(np.float32)])
        self.phase = (pos[-1] + self.step - len(y)) if len(pos) else self.phase - len(y)
        self.last = float(y[-1])

    def record(self, numframes):
        while len(self.out) < numframes:
            need = max(1, int(np.ceil((numframes - len(self.out)) * self.step)))
            data, _overflow = self.stream.read(need)
            self._convert(np.asarray(data, np.float32).mean(axis=1))   # stereo twin of a mono mic: channels alike
        res, self.out = self.out[:numframes], self.out[numframes:]
        return res[:, None]


class _SilentRecorder:
    """No speaker loopback: silence as the echo reference (nothing is playing that could echo)."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, numframes):
        return np.zeros((numframes, 1), np.float32)


class LiveInput:
    """Reads the default microphone + the default speaker's loopback; feeds the Listener in a thread."""

    def __init__(self, listener, mic=""):
        self.listener = listener
        self.mic = (mic or "").strip()     # bridge_config "listening" -> "microphone": part of its name; "" = default
        self.mic_missing = None            # set when the chosen microphone is not there (the default is used)
        self.error = None
        self.running = False
        self.enabled = True
        self.fallback = None          # set when soundcard could not open a device and a fallback is used
        self.no_echo_ref = None       # set when a speaker exists but its loopback could not be opened (review 25)
        self.mic_name = ""            # the microphone actually opened
        self.headset = False          # mic + sound are one Bluetooth headset: its music side is never captured
        self.device = ""              # the microphone in use now (chosen automatically)
        self.notes = []               # "using X" / "X sends only silence - trying another" (the bridge logs them)
        self.trouble = None           # every microphone failed: retried every ALL_FAILED_RETRY s (panel note)
        self.lost_ms = []             # sound lost per full minute of a session (audio received vs time passed)
        self._win_t0, self._win_n = None, 0

    def available(self):
        try:
            import soundcard as sc
            if sc.default_microphone() is not None:
                return True
        except Exception:  # noqa: BLE001
            pass
        try:                                            # soundcard cannot list it: sounddevice may (see _SdRecorder)
            import sounddevice as sd
            if sd.query_devices(kind="input") is not None:
                return True
        except Exception:  # noqa: BLE001
            pass
        self.error = "no microphone"
        return False

    def _speaker_name(self):
        try:
            if self._sc is not None:
                spk = self._sc.default_speaker()
                return spk.name if spk is not None else ""
        except Exception:  # noqa: BLE001
            pass
        try:
            import sounddevice as sd
            return sd.query_devices(kind="output")["name"]
        except Exception:  # noqa: BLE001
            return ""

    def _has_speaker(self):
        try:
            if self._sc is not None:
                return self._sc.default_speaker() is not None     # soundcard answered: that is the answer
        except Exception:  # noqa: BLE001 - soundcard could not tell: ask sounddevice
            pass
        try:
            import sounddevice as sd
            return sd.query_devices(kind="output") is not None
        except Exception:  # noqa: BLE001
            return False

    def _open(self, stack, make, fallback, what):
        """make() -> a soundcard recorder; when soundcard cannot open the device (some USB webcams, e.g. the Logitech
        C270, report a plain PCM format and soundcard asserts on it), use fallback() instead."""
        try:
            if self._sc is None:
                raise RuntimeError("soundcard not available")
            return stack.enter_context(make())
        except Exception as e:  # noqa: BLE001
            self.fallback = f"{what}: {type(e).__name__} {e}".strip()
            return stack.enter_context(fallback())

    def start(self):
        if not self.available():
            return False
        self.running = True
        threading.Thread(target=self._run, daemon=True).start()
        return True

    # ---- automatic microphone choice (owner 2026-11-17: "whether I am connected to headphones or a microphone, it
    # should capture whichever I am connected with")
    def _mic_names(self):
        """The microphones Windows has now (soundcard; sounddevice's WASAPI list when soundcard is missing)."""
        if self._sc is not None:
            try:
                return [m.name for m in self._sc.all_microphones()]
            except Exception:  # noqa: BLE001 - cannot list: the default microphone ("")
                return []
        try:
            import sounddevice as sd
            apis = sd.query_hostapis()
            return [d["name"] for d in sd.query_devices()
                    if d["max_input_channels"] > 0 and "WASAPI" in apis[d["hostapi"]]["name"]]
        except Exception:  # noqa: BLE001
            return []

    def _default_mic_name(self):
        try:
            if self._sc is not None:
                return self._sc.default_microphone().name
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _prefer(self, names):
        """Microphones in order of preference: the configured one ("microphone" setting, part of its name); a headset
        (the same device as the speaker, or a headset-like name: closest to the mouth); the Windows default; the rest."""
        spk, default = self._speaker_name(), self._default_mic_name()

        def rank(name):
            low = name.lower()
            if self.mic and self.mic.lower() in low:
                return 0
            if same_device(name, spk) or HEADSET_WORDS.search(name):
                return 1
            if name == default:
                return 2
            return 3
        return sorted(names, key=lambda n: (rank(n), names.index(n)))

    def take_lost(self):
        """ms of sound lost in the full minutes measured since the last call (None: no full minute yet)."""
        got, self.lost_ms = self.lost_ms, []
        return sum(got) / len(got) if got else None

    def take_notes(self):
        """What happened to the microphone since the last call (the bridge logs it): "using X", "switched ..."."""
        notes, self.notes = self.notes, []
        return notes

    def _run(self):
        import contextlib
        try:
            import soundcard as sc
        except Exception:  # noqa: BLE001
            sc = None
        self._sc = sc

        def loop_rec():
            spk = sc.default_speaker()
            return sc.get_microphone(spk.name, include_loopback=True).recorder(
                samplerate=SR, channels=1, blocksize=FRAME)

        dead, seen, opened_once, error = {}, None, False, None
        while self.running:
            names = self._mic_names()
            if names != seen:
                dead, seen = {}, names                    # a device came or went: every microphone gets a new chance
            now = time.time()
            dead = {k: v for k, v in dead.items() if now - v < RETRY_DEAD_SECONDS}    # retried after a minute
            if names and self.mic and not any(self.mic.lower() in n.lower() for n in names):
                self.mic_missing = f'"{self.mic}" not found - using another microphone'
            else:
                self.mic_missing = None
            # the list cannot be read: the configured microphone by name, else the default ("")
            order = [n for n in self._prefer(names) if n not in dead] or ([self.mic or ""] if not names else [])
            if not order:                                 # every microphone is silent: wait for one to come back
                time.sleep(1.0)
                continue
            choice = order[0]
            try:
                reason = self._capture(sc, choice, loop_rec, contextlib, opened_once, names)
            except Exception as e:  # noqa: BLE001 - this microphone failed (unplugged, driver): try the next one
                reason, error = "failed", e
            opened_once = True
            if reason in ("silent", "failed"):
                dead[choice] = time.time()
                if len(dead) >= len(names) and reason == "failed":
                    # every microphone failed at once (Bluetooth switching, a driver hiccup - the owner's headset
                    # 2026-11-18): listening does NOT stop for good - the panel says so and all are tried again
                    if self.trouble is None and self.listener is not None and hasattr(self.listener, "reset_turn"):
                        self.listener.reset_turn()        # review 56: a sentence cut off here is forgotten, never
                        #                                   "hearing" for as long as no microphone works
                    self.trouble = (f"the microphone is reconnecting ({type(error).__name__}) - trying again every "
                                    f"{ALL_FAILED_RETRY:.0f} s")
                    time.sleep(ALL_FAILED_RETRY)
                    dead = {}
                    continue
                self.notes.append(f"{choice or 'the default microphone'} " +
                                  ("sends only silence" if reason == "silent" else f"failed ({type(error).__name__})")
                                  + " - trying another microphone")

    def _capture(self, sc, choice, loop_rec, contextlib, reopened, names):
        """Capture from one microphone until it should change -> "devices" (a device came / went: choose again),
        "silent" (only exact zeros for SILENT_SECONDS: a stuck / muted mic), "stopped"."""
        def mic_rec():
            m = None
            if choice:
                try:
                    m = sc.get_microphone(choice)
                except Exception:  # noqa: BLE001 - not there: the default microphone
                    if choice == self.mic:
                        self.mic_missing = f'"{self.mic}" not found - using the default microphone'
            m = m or sc.default_microphone()
            self.mic_name = getattr(m, "name", "")
            return m.recorder(samplerate=SR, channels=1, blocksize=FRAME)

        def sd_rec():
            return _SdRecorder(choice)
        with contextlib.ExitStack() as stack:
            mr = self._open(stack, mic_rec, sd_rec, "microphone")
            if isinstance(mr, _SdRecorder):
                self.mic_name = getattr(mr, "dev_name", "") or choice
            self.device = self.mic_name or choice
            self.notes.append(f"using {self.device}" + (
                f" ({mr.rate} Hz, {getattr(mr, 'channels', 1)} channel(s) -> 16 kHz mono, own low-pass + resampling)"
                if isinstance(mr, _SdRecorder) else " (16 kHz mono from Windows)"))
            self.trouble = None                           # a microphone works again
            self._win_t0 = None                           # lost sound is measured afresh on this device
            self.headset = same_device(self.mic_name, self._speaker_name())
            if self.listener is not None and hasattr(self.listener, "headset_mode"):
                self.listener.headset_mode = self.headset     # what is heard while she speaks is checked by text
            self.no_echo_ref = None
            if self.headset:
                # one Bluetooth headset for mic and sound: capturing its music side switches it out of call
                # mode (lost audio, a silent mic, her voice muted). With headphones there is no echo to cancel.
                lr = stack.enter_context(_SilentRecorder())
            else:
                # no speaker loopback: nothing plays that could echo - a silent reference
                lr = self._open(stack, loop_rec, _SilentRecorder, "speaker loopback")
            silent = isinstance(lr, _SilentRecorder) and not self.headset
            if silent and self._has_speaker():
                # a speaker plays Nancy's voice but there is no reference to cancel it: say so (the bridge
                # logs it and /mic shows it) - she could hear herself as the person
                self.no_echo_ref = NO_ECHO_NOTE
            if reopened and self.listener is not None and hasattr(self.listener, "realign"):
                self.listener.realign()                   # another device: echo cancellation measures afresh
            # capture time of frame n = t_start + n frames (right also when this loop is behind and record()
            # hands out buffered frames at once). Re-anchored to the PC clock (a) when a session starts and (b)
            # whenever record() had to WAIT for audio - then this frame was captured just now - and the count
            # has drifted more than 0.05 s (a dropped block of 32 ms, a sound card clock slightly off).
            dt = FRAME / SR
            t_start, n, was_enabled, zeros = None, 0, False, 0
            while self.running:
                t_ask = time.time()
                m = mr.record(numframes=FRAME)[:, 0]
                waited = time.time() - t_ask
                r = lr.record(numframes=FRAME)[:, 0]
                n += 1
                zeros = zeros + 1 if not np.any(m) else 0
                if zeros * dt >= SILENT_SECONDS:
                    return "silent"                       # a live microphone always hears a little noise
                if n % DEVICE_CHECK_FRAMES == 0 and self._mic_names() != names:
                    return "devices"                      # headset connected / unplugged: choose again
                if silent and n % RETRY_LOOPBACK_FRAMES == 0:
                    # QA 43 / review 44: no echo reference (no speaker at Start, or its sound could not be
                    # captured) - try again: headphones / a speaker may have come since. Captured -> echo
                    # cancellation is back (measured afresh) and the warning goes; a speaker that exists but
                    # cannot be captured -> the warning
                    try:
                        lr = stack.enter_context(loop_rec())
                        silent, self.no_echo_ref = False, None
                        if self.listener is not None and hasattr(self.listener, "realign"):
                            self.listener.realign()
                    except Exception:  # noqa: BLE001 - still not possible: keep the silent reference
                        if not self.no_echo_ref and self._has_speaker():
                            self.no_echo_ref = NO_ECHO_NOTE
                now = time.time()
                expected = (t_start + n * dt) if t_start is not None else None
                fresh = waited >= 0.5 * dt
                if expected is None or (self.enabled and not was_enabled) or expected > now + 0.02 \
                        or (fresh and abs(now - expected) > 0.05):
                    t_start = now - n * dt                # this frame just finished recording
                was_enabled = self.enabled
                if self.enabled:
                    self.listener.feed(m, r, captured_at=t_start + n * dt)
                    # sound really lost: audio received against the time passed, per full minute of a session
                    if self._win_t0 is None:
                        self._win_t0, self._win_n = now - dt, 0
                    self._win_n += 1
                    if now - self._win_t0 >= LOST_WINDOW and fresh:    # caught up (had to wait for audio):
                        #                                   sound still waiting to be read is not lost (QA 56)
                        self.lost_ms.append(max(0.0, (now - self._win_t0 - self._win_n * dt) * 1000.0))
                        self._win_t0, self._win_n = now, 0
                else:
                    self._win_t0 = None
        return "stopped"
