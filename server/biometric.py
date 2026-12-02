"""
Biometric engine abstraction for C.C.E.

PRODUCTION engine: OpenCVEngine
  * detection  : YuNet   (face_detection_yunet_2023mar.onnx)   -> bbox, score, 5 landmarks
  * recognition: SFace   (face_recognition_sface_2021dec.onnx)  -> 128-d embedding, cosine matching
  * optional passive anti-spoof (PAD): any MiniFASNet-style ONNX classifier (see PAD notes below)

The engine FAILS CLOSED: if the model files are not installed, `ready()` is False and every
verification request is refused. There is no code path that returns a match without a model.

StubEngine exists ONLY for automated tests (CCE_ENV=test). It is refused in any other environment.
"""
import os
import threading

import cv2
import numpy as np

MODEL_DIR = os.environ.get("CCE_MODEL_DIR", os.path.join(os.path.dirname(__file__), "..", "models"))
YUNET = os.path.join(MODEL_DIR, "face_detection_yunet_2023mar.onnx")
SFACE = os.path.join(MODEL_DIR, "face_recognition_sface_2021dec.onnx")
PAD_MODEL = os.path.join(MODEL_DIR, "anti_spoof.onnx")  # optional


class Face:
    __slots__ = ("box", "score", "lm", "yaw", "embedding", "sharpness", "row")

    def to_public(self, w, h):
        x, y, bw, bh = self.box
        return {
            "box": [x / w, y / h, bw / w, bh / h],  # normalised
            "score": round(float(self.score), 3),
            "yaw": round(float(self.yaw), 3),
            "size": round(float(bw / w), 3),
        }


def yaw_from_landmarks(lm):
    """Signed head-turn estimate from the 5 YuNet landmarks (re, le, nose, rm, lm; image coordinates).
    Returns ~0 when frontal; positive when the nose moves toward the image right (user's LEFT, unmirrored frame)."""
    re, le, nose = lm[0], lm[1], lm[2]
    eye_mid = (re + le) / 2.0
    eye_dist = max(1e-6, float(np.linalg.norm(le - re)))
    return float((nose[0] - eye_mid[0]) / eye_dist)


class BaseEngine:
    id = "base"

    def ready(self):
        return False, "not implemented"

    def analyze(self, bgr, want_embedding=False):
        raise NotImplementedError

    def pad_available(self):
        return False

    def pad_real_probability(self, bgr, face):
        return None


class OpenCVEngine(BaseEngine):
    id = "opencv-yunet2023mar+sface2021dec"

    def __init__(self):
        self._det = None
        self._rec = None
        self._pad = None
        self._lock = threading.Lock()
        self._reason = None
        self._load()

    def _load(self):
        missing = [os.path.basename(p) for p in (YUNET, SFACE) if not os.path.isfile(p)]
        if missing:
            self._reason = f"Missing model file(s) in {os.path.abspath(MODEL_DIR)}: {', '.join(missing)}"
            return
        try:
            self._det = cv2.FaceDetectorYN_create(YUNET, "", (320, 320), 0.9, 0.3, 5000)
            self._rec = cv2.FaceRecognizerSF_create(SFACE, "")
            if os.path.isfile(PAD_MODEL):
                import onnxruntime as ort
                self._pad = ort.InferenceSession(PAD_MODEL, providers=["CPUExecutionProvider"])
        except Exception as e:  # pragma: no cover
            self._reason = f"Failed to load models: {e}"
            self._det = self._rec = None

    def ready(self):
        if self._det is None or self._rec is None:
            return False, self._reason or "models not loaded"
        return True, "ok"

    def pad_available(self):
        return self._pad is not None

    def analyze(self, bgr, want_embedding=False):
        ok, why = self.ready()
        if not ok:
            raise RuntimeError(why)
        h, w = bgr.shape[:2]
        with self._lock:  # OpenCV DNN objects are not thread-safe
            self._det.setInputSize((w, h))
            _, rows = self._det.detect(bgr)
            faces = []
            for r in (rows if rows is not None else []):
                f = Face()
                f.row = r
                f.box = (float(r[0]), float(r[1]), float(r[2]), float(r[3]))
                f.lm = np.array(r[4:14], dtype=np.float32).reshape(5, 2)
                f.score = float(r[14])
                f.yaw = yaw_from_landmarks(f.lm)
                x0, y0 = max(0, int(f.box[0])), max(0, int(f.box[1]))
                crop = bgr[y0:y0 + int(f.box[3]), x0:x0 + int(f.box[2])]
                f.sharpness = float(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()) if crop.size else 0.0
                f.embedding = None
                if want_embedding:
                    aligned = self._rec.alignCrop(bgr, r)
                    emb = self._rec.feature(aligned).flatten().astype(np.float32)
                    f.embedding = emb / (np.linalg.norm(emb) + 1e-9)
                faces.append(f)
        faces.sort(key=lambda f: f.box[2] * f.box[3], reverse=True)
        return faces

    # PAD notes: Silent-Face-Anti-Spoofing style MiniFASNet models take an 80x80 BGR crop taken with a
    # context scale (2.7 / 4.0) around the face box and output 3 logits where index 1 = "real".
    # Validate the class order of YOUR model before enabling CCE_REQUIRE_PAD=1.
    def pad_real_probability(self, bgr, face):
        if self._pad is None:
            return None
        h, w = bgr.shape[:2]
        x, y, bw, bh = face.box
        scale = min((h - 1) / bh, (w - 1) / bw, 2.7)
        nw, nh = bw * scale, bh * scale
        cx, cy = x + bw / 2, y + bh / 2
        x0, y0 = max(0, int(cx - nw / 2)), max(0, int(cy - nh / 2))
        x1, y1 = min(w - 1, int(cx + nw / 2)), min(h - 1, int(cy + nh / 2))
        crop = cv2.resize(bgr[y0:y1, x0:x1], (80, 80)).astype(np.float32)
        inp = np.transpose(crop, (2, 0, 1))[None]
        out = self._pad.run(None, {self._pad.get_inputs()[0].name: inp})[0][0]
        e = np.exp(out - out.max())
        return float((e / e.sum())[1])


class StubEngine(BaseEngine):
    """TEST ONLY. Decodes a synthetic 'face' from pixel (0,0): B,G = identity seed, R = pose code.
    Not a recogniser. Constructing it outside CCE_ENV=test raises."""
    id = "stub-test-only"

    def __init__(self):
        if os.environ.get("CCE_ENV") != "test":
            raise RuntimeError("StubEngine is for automated tests only")

    def ready(self):
        return True, "ok (TEST ENGINE)"

    def analyze(self, bgr, want_embedding=False):
        px = bgr[0, 0].astype(int)  # B,G,R (jpeg-lossy so quantise)
        if bgr[0:8, 0:8].mean() < 5:  # "no face"
            return []
        seed = int(round(px[0] / 8)) * 64 + int(round(px[1] / 8))
        pose = int(round(px[2] / 64))  # 0 centre, 1 left, 2 right, 3 = no-turn photo
        f = Face()
        h, w = bgr.shape[:2]
        f.box = (w * 0.25, h * 0.2, w * 0.5, h * 0.6)
        f.lm = np.zeros((5, 2), dtype=np.float32)
        f.row = None
        f.score = 0.99
        f.yaw = {0: 0.0, 1: 0.35, 2: -0.35, 3: 0.0}.get(pose, 0.0)
        f.sharpness = 500.0
        f.embedding = None
        if want_embedding:
            v = np.random.RandomState(seed).randn(128).astype(np.float32)
            v += np.random.RandomState(seed + 7919).randn(128).astype(np.float32) * 0.05
            f.embedding = v / np.linalg.norm(v)
        return [f]


_engine = None
_engine_lock = threading.Lock()


def get_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = StubEngine() if os.environ.get("CCE_ENV") == "test" and os.environ.get("CCE_STUB_ENGINE") == "1" else OpenCVEngine()
        return _engine


def set_engine(e):  # tests
    global _engine
    _engine = e


def decode_image(data: bytes, max_side=1280):
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("unreadable image")
    h, w = img.shape[:2]
    if max(h, w) > max_side:
        s = max_side / max(h, w)
        img = cv2.resize(img, (int(w * s), int(h * s)))
    return img


def cosine(a, b):
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
