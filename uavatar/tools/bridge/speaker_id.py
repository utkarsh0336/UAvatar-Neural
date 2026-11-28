"""One voice per session (docs/Listening_Rules.md "One voice per session", owner 2026-11-19).

Nancy learns the voice of the person she talks with from the session's first clear spoken turn and ignores turns in
another voice (other people in the room, a TV) until the session ends. A voice fingerprint = the CAM++ speaker model
(3D-Speaker, trained on VoxCeleb; offline, ONNX via sherpa-onnx, ~30 ms per turn on the CPU).
"""
import os
import threading

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "speaker_models", "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx")
SR = 16000

SAME = 0.30            # similarity at or above this = the learned voice (measured: same 0.45-0.81, others <= 0.18)
SAME_SHORT = 0.20      # ... for a turn under SHORT_SECS ("No.", "Okay." score lower: 0.49 for a 0.6 s "No.")
SHORT_SECS = 1.0
LEARN_SECS = 1.0       # the voice is learned from a turn with at least this much audio ...
LEARN_CONF = 0.5       # ... that Whisper understood this well
REFINE = 0.45          # a later turn this similar ...
REFINE_SECS = 1.5      # ... and this long refines the voice
REFINE_MAX = 5         # the learned voice is the mean of at most this many turns (newer ones keep counting)
MIN_SECS = 0.4         # shorter audio says nothing about the voice: never judged "another voice"


class VoiceLock:
    """learn / judge / reset - thread-safe (capture thread: barge-in check; worker thread: finished turns)."""

    def __init__(self, embed):
        self._embed = embed                  # fn(float32 16 kHz audio) -> 1-D vector
        self._lock = threading.Lock()
        self._voice = None
        self._n = 0

    @property
    def learned(self):
        return self._voice is not None

    def reset(self):
        with self._lock:
            self._voice, self._n = None, 0

    def _vec(self, audio):
        v = np.asarray(self._embed(np.asarray(audio, np.float32)), np.float64)
        n = np.linalg.norm(v)
        return v / n if n > 0 else v

    def similarity(self, audio):
        """Similarity of this audio's voice with the learned one (None: nothing learned / too short)."""
        with self._lock:
            if self._voice is None or len(audio) < MIN_SECS * SR:
                return None
            return float(self._vec(audio) @ self._voice)

    def judge(self, audio, confidence=1.0, learn=True):
        """-> (verdict, similarity): "learned" (this turn became the voice), "same", "other", "unknown" (nothing
        learned yet and this turn cannot teach it / too short to judge). learn=False: never learns or refines (a call
        for help in another voice is answered, never becomes the voice)."""
        secs = len(audio) / SR
        with self._lock:
            if self._voice is None:
                if learn and secs >= LEARN_SECS and confidence >= LEARN_CONF:
                    self._voice, self._n = self._vec(audio), 1
                    return "learned", None
                return "unknown", None
            if secs < MIN_SECS:
                return "unknown", None
            v = self._vec(audio)
            sim = float(v @ self._voice)
            if sim < (SAME_SHORT if secs < SHORT_SECS else SAME):
                return "other", sim
            if learn and sim >= REFINE and secs >= REFINE_SECS:
                self._n = min(self._n + 1, REFINE_MAX)
                m = self._voice + (v - self._voice) / self._n
                self._voice = m / (np.linalg.norm(m) or 1.0)
            return "same", sim


def load(model=MODEL, threads=2):
    """A VoiceLock with the CAM++ model, or (None, why) when it cannot be used (Nancy then answers every voice)."""
    if not os.path.exists(model):
        return None, f"speaker model missing ({os.path.relpath(model, HERE)})"
    try:
        import sherpa_onnx
    except ImportError:
        return None, "sherpa-onnx is not installed (pip install sherpa-onnx)"
    try:
        ex = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model, num_threads=threads, provider="cpu"))
    except Exception as e:  # noqa: BLE001 - a broken model must not stop listening
        return None, f"speaker model could not be loaded: {str(e)[:100]}"

    def embed(audio):
        s = ex.create_stream()
        s.accept_waveform(SR, audio)
        s.input_finished()
        return ex.compute(s)

    return VoiceLock(embed), ""
