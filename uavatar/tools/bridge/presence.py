"""Noticing the person through the webcam (docs/Listening_Rules.md, "Noticing the person"; owner decision 2026-11-17).

Nancy greets someone who sits down in front of the PC. The camera NEVER steers her gaze, and seeing nobody NEVER stops
listening or an answer. Privacy: the camera is open only while a session is on; every frame is checked for a face in
memory and dropped at once - no image is saved, logged or sent anywhere.

Face detection: YuNet (vision/face_detection_yunet_2023mar.onnx, OpenCV model zoo, MIT licence) - about 4 ms per
320x240 frame on this PC."""
import os
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "vision", "face_detection_yunet_2023mar.onnx")

CHECK_EVERY = 0.33          # seconds between face checks (~3 a second is plenty to notice someone sit down)
ARRIVE_HITS = 3             # a face in 3 of the last 4 checks (about 1 s) = someone is there
AWAY_AFTER = 30.0           # no face AND no movement for 30 s = away (people look down or aside while talking)


class Presence:
    """Tracks whether someone is in front of the camera. `on_arrive(away_seconds)` is called when someone arrives;
    away_seconds is how long nobody had been seen (None: nobody seen since the camera opened, i.e. not yet known).

    open_camera() -> object with read() -> (ok, frame) and release(); detect(frame) -> True if a face is in it;
    wanted() -> True while the camera should be on (a session is on); now() -> seconds (a clock, for tests)."""

    def __init__(self, open_camera, detect, wanted, on_arrive, now=time.monotonic, sleep=time.sleep, log=print,
                 moving=None):
        self.open_camera, self.detect, self.wanted, self.on_arrive = open_camera, detect, wanted, on_arrive
        # moving(frame) -> True when something moves in view (QA 40: a seated reader is not gone); None = faces only
        self.moving = moving
        self.last_motion = None
        self.now, self.sleep, self.log = now, sleep, log
        self.present = False
        self.recent = []                 # the last 4 checks: True / False (no frames are kept)
        self.last_face = None            # when a face was last seen (clock seconds)
        self.empty_since = None          # since when nobody has been seen (None: not known yet)
        self.cam = None
        self.state = "off"               # off | on | no camera
        self.running = False

    def _open(self):
        try:
            cam = self.open_camera()
        except Exception as e:  # noqa: BLE001
            cam, err = None, e
        else:
            err = None
        if cam is None:
            if self.state != "no camera":
                self.log(f"camera: not available ({type(err).__name__ if err else 'none found'}) - no greetings")
            self.state = "no camera"
            return False
        self.cam, self.state = cam, "on"
        self.present, self.recent, self.last_face, self.empty_since = False, [], None, None
        self.log("camera: on (frames are checked for a face in memory only, never saved)")
        return True

    def _close(self):
        if self.cam is not None:
            try:
                self.cam.release()
            except Exception:  # noqa: BLE001
                pass
            self.cam = None
            self.log("camera: off")
        self.state = "off" if self.state == "on" else self.state
        self.present, self.recent = False, []

    def step(self):
        """One check (the thread calls this every CHECK_EVERY seconds; tests call it directly)."""
        if not self.wanted():
            self._close()
            if self.state == "no camera":
                self.state = "off"           # try again at the next session
            return
        if self.cam is None and (self.state == "no camera" or not self._open()):
            return
        ok, frame = self.cam.read()
        face = bool(ok and frame is not None and self.detect(frame))
        moved = bool(ok and frame is not None and self.moving is not None and self.moving(frame))
        frame = None                        # dropped at once - never kept
        t = self.now()
        self.recent = (self.recent + [face])[-4:]
        if face:
            self.last_face = t
        if moved:
            self.last_motion = t
        if not self.present:
            if sum(self.recent) >= ARRIVE_HITS:
                away = (t - self.empty_since) if self.empty_since is not None else None
                self.present, self.empty_since = True, None
                self.log("camera: someone arrived")
                self.on_arrive(away)
            elif self.empty_since is None and len(self.recent) >= 4 and not any(self.recent):
                self.empty_since = t        # nobody there from the start: the empty time counts from now
        elif self.last_face is not None and t - max(self.last_face, self.last_motion or 0.0) >= AWAY_AFTER:
            self.present, self.empty_since = False, max(self.last_face, self.last_motion or 0.0)
            self.log("camera: nobody seen")

    def run(self):
        self.running = True
        while self.running:
            try:
                self.step()
            except Exception as e:  # noqa: BLE001 - a camera hiccup must never take the bridge down
                self.log(f"camera: error {type(e).__name__} - closed")
                self._close()
                self.state = "no camera"
            self.sleep(CHECK_EVERY)
        self._close()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="presence").start()

    def stop(self):
        self.running = False


def windows_camera_names():
    """The video input devices in DirectShow order - the same order OpenCV's CAP_DSHOW indexes use. [] when it cannot
    be read (not Windows, COM error). Plain ctypes COM (no extra package)."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import HRESULT, POINTER, byref, c_void_p, c_ulong, c_ushort, c_wchar_p, WINFUNCTYPE

    class GUID(ctypes.Structure):
        _fields_ = [("a", c_ulong), ("b", c_ushort), ("c", c_ushort), ("d", ctypes.c_ubyte * 8)]

    def guid(s):
        import uuid
        u = uuid.UUID(s)
        g = GUID()
        g.a, g.b, g.c = u.fields[0], u.fields[1], u.fields[2]
        g.d[:] = list(u.bytes[8:])
        return g

    class VARIANT(ctypes.Structure):
        _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                    ("val", c_void_p), ("pad", c_void_p)]

    def method(obj, index, *argtypes):
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        return WINFUNCTYPE(HRESULT, c_void_p, *argtypes)(vtbl[index])

    ole32, oleaut32 = ctypes.windll.ole32, ctypes.windll.oleaut32
    oleaut32.VariantClear.argtypes = [POINTER(VARIANT)]
    names = []
    inited = ole32.CoInitialize(None) in (0, 1)
    try:
        dev_enum = c_void_p()
        if ole32.CoCreateInstance(byref(guid("62BE5D10-60EB-11d0-BD3B-00A0C911CE86")), None, 1,
                                  byref(guid("29840822-5B84-11D0-BD3B-00A0C911CE86")), byref(dev_enum)) != 0:
            return []
        enum = c_void_p()
        hr = method(dev_enum, 3, POINTER(GUID), POINTER(c_void_p), c_ulong)(
            dev_enum, byref(guid("860BB310-5D01-11d0-BD3B-00A0C911CE86")), byref(enum), 0)
        method(dev_enum, 2)(dev_enum)                                   # Release
        if hr != 0 or not enum:                                         # S_FALSE: no video devices
            return []
        nxt = method(enum, 3, c_ulong, POINTER(c_void_p), POINTER(c_ulong))
        while True:
            mon, got = c_void_p(), c_ulong()
            if nxt(enum, 1, byref(mon), byref(got)) != 0 or not got.value:
                break
            bag = c_void_p()
            if method(mon, 9, c_void_p, c_void_p, POINTER(GUID), POINTER(c_void_p))(
                    mon, None, None, byref(guid("55272A00-42CB-11CE-8135-00AA004BB851")), byref(bag)) == 0:
                v = VARIANT()
                if method(bag, 3, c_wchar_p, POINTER(VARIANT), c_void_p)(bag, "FriendlyName", byref(v), None) == 0:
                    names.append(ctypes.wstring_at(v.val) if v.val else "")
                    oleaut32.VariantClear(byref(v))
                else:
                    names.append("")
                method(bag, 2)(bag)
            method(mon, 2)(mon)
        method(enum, 2)(enum)
    except Exception:  # noqa: BLE001 - only a convenience: the index is used instead
        return names
    finally:
        if inited:
            ole32.CoUninitialize()
    return names


def camera_index(name="", index=0, names=None):
    """The OpenCV index of the camera whose Windows name contains `name` (QA 40: "index 0" may be a built-in camera);
    `index` when no name is given or none matches."""
    if name:
        names = windows_camera_names() if names is None else names
        for i, n in enumerate(names):
            if name.lower() in (n or "").lower():
                return i
    return int(index)


def motion_detector():
    """-> moving(frame) -> True when something moves in view. Compares a 32x24 grey thumbnail with the previous one
    (nothing recognisable is kept); the threshold follows the camera's own noise (the quietest recent difference)."""
    import cv2
    state = {"prev": None, "diffs": []}

    def moving(frame):
        small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (32, 24), interpolation=cv2.INTER_AREA)
        prev, state["prev"] = state["prev"], small
        if prev is None:
            return False
        d = float(cv2.absdiff(small, prev).mean())
        state["diffs"] = (state["diffs"] + [d])[-90:]                  # ~30 s of checks
        noise = min(state["diffs"])
        return d > max(1.0, 2.5 * noise)
    return moving


def opencv_camera(index=0, name=""):
    """The webcam through OpenCV (DirectShow on Windows), 320x240 - small frames, enough to find a face."""
    import cv2
    index = camera_index(name, index)
    cam = cv2.VideoCapture(int(index), cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
    if not cam.isOpened():
        cam.release()
        return None
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, 320)
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, 240)
    return cam


def yunet_detector(score=0.7):
    """-> detect(frame) -> True when a face is in the frame (YuNet)."""
    import cv2
    state = {}

    def detect(frame):
        h, w = frame.shape[:2]
        d = state.get("det")
        if d is None or state.get("size") != (w, h):
            d = state["det"] = cv2.FaceDetectorYN.create(MODEL, "", (w, h), score)
            state["size"] = (w, h)
        _, faces = d.detect(frame)
        return faces is not None and len(faces) > 0
    return detect
