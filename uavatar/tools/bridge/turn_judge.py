"""The bridge's verdict on Stop for each spoken turn (docs/Listening_Rules.md). One module for the real bridge
(nancy_bridge.py) AND the fake one the app tests use (tools/fake_bridge.py), so the tests always judge Stop exactly
like the real bridge.

The person presses Stop -> note_stop() remembers the time. Each turn is judged by its OWN audio times (its
speech_start "at" and its speech_end "at" minus "silence"), not by when the bridge got round to it: so a turn that
was spoken before Stop but processed after it (the listener running behind) is judged correctly too.
A turn's speech_end gets "stopped_before_stop" for the FIRST Stop pressed after the turn began:
  true  - the person had stopped speaking no later than STOP_GRACE after that Stop (their question is kept)
  false - they were still talking at that Stop (the turn is dropped)
A turn that began after every Stop gets no verdict. All on the bridge's own clock (the same clock as "at")."""
import time

STOP_GRACE = 0.2        # s: a person who stopped speaking up to this long after pressing Stop still "had finished"
STOP_MAX_AGE = 120.0    # s: a Stop time older than this is dropped (no turn that long is still waiting for it)


class TurnJudge:
    """Not thread-safe by itself: the caller holds its own lock."""

    def __init__(self):
        self.starts = {}            # turn id -> audio time its speech started (started, not yet ended)
        self.stop_times = []        # times Stop was pressed (recent ones only)

    @property
    def speaking(self):
        return set(self.starts)

    def clear(self):
        """The mic was switched off / the listener replaced: no turn of it will end any more."""
        self.starts.clear()
        self.stop_times.clear()

    def note_stop(self, now=None):
        self.stop_times.append(time.time() if now is None else now)

    def judge(self, e, now=None):
        """Track the turn of a listener event; a speech_end gets the verdict (only if a Stop came after the turn
        began). Changes the event in place."""
        now = time.time() if now is None else now
        self.stop_times = [s for s in self.stop_times if now - s <= STOP_MAX_AGE]
        turn, kind = e.get("turn"), e.get("kind")
        if kind == "speech_start":
            self.starts[turn] = float(e.get("at", now))     # a reused id starts again from its own new start
        elif kind == "speech_end":
            at = float(e.get("at", now))
            began = self.starts.pop(turn, at - float(e.get("seconds", 0.0) or 0.0))
            after = [s for s in self.stop_times if s > began]     # a Stop at the same instant came first
            if after:
                stopped = at - float(e.get("silence", 0.0))
                e["stopped_before_stop"] = stopped <= min(after) + STOP_GRACE
        elif kind in ("utterance", "noise"):
            self.starts.pop(turn, None)
