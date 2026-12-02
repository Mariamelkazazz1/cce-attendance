"""Face enrolment and verification flows built on server/biometric.py.

Security model
  * Every scan/enrolment needs a single-use, server-issued, random liveness challenge (sequence of head poses).
  * Pose is measured server-side from landmarks; frames must show the requested poses AND the same person.
  * Optional passive anti-spoof model (CCE_REQUIRE_PAD=1 makes it mandatory -> refuses if not installed).
  * 1:1 match against the logged-in employee's templates, plus a 1:N check so a face that looks MORE like
    another employee is rejected. Employees can therefore never register for someone else.
"""
import base64
import hashlib
import json
import os
import random
import secrets
from datetime import timedelta

import numpy as np

from . import db, security
from .biometric import get_engine, decode_image, cosine
from .core import (setting_f, setting_i, utcnow, iso, parse_iso, audit, security_event)

POSES = ("center", "left", "right")
INSTRUCTIONS = {"center": "Look straight at the camera", "left": "Turn your head to your LEFT",
                "right": "Turn your head to your RIGHT"}


class FaceError(Exception):
    def __init__(self, code, message, http=422):
        super().__init__(message)
        self.code, self.message, self.http = code, message, http


def engine_ready():
    ok, why = get_engine().ready()
    if not ok:
        raise FaceError("ENGINE_NOT_READY", f"Face engine not available: {why}", 503)
    if os.environ.get("CCE_REQUIRE_PAD") == "1" and not get_engine().pad_available():
        raise FaceError("ENGINE_NOT_READY", "Passive anti-spoof model is required but not installed.", 503)


def b64_to_bytes(s):
    if "," in s[:64]:
        s = s.split(",", 1)[1]
    return base64.b64decode(s, validate=False)


# ---------------------------------------------------------------- challenges
def _store_challenge(table, steps, **owner):
    cid = secrets.token_urlsafe(18)
    now = utcnow()
    cols = ",".join(owner)
    db.x(f"INSERT INTO {table}(id,{cols},steps_json,created_at,expires_at) VALUES(?,{','.join('?' * len(owner))},?,?,?)",
         (cid, *owner.values(), json.dumps(steps), iso(now), iso(now + timedelta(seconds=setting_i("challenge_ttl_seconds")))))
    return {"challenge_id": cid, "steps": steps, "instructions": [INSTRUCTIONS[s_] for s_ in steps], "expires_in": setting_i("challenge_ttl_seconds")}


def new_challenge(user_id, purpose="ENROLL"):
    """Supervised enrolment: centre, left, right (bound to the employee being enrolled)."""
    engine_ready()
    return _store_challenge("liveness_challenges", ["center", "left", "right"], user_id=user_id, purpose=purpose)


def new_station_challenge(device_id):
    """Attendance station: look straight, then turn both ways in a random order. Not bound to any person."""
    engine_ready()
    turns = ["left", "right"]
    random.SystemRandom().shuffle(turns)
    return _store_challenge("station_challenges", ["center", *turns], device_id=device_id)


def _consume_challenge(cid, user_id, purpose):
    c = db.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        r = c.execute("SELECT * FROM liveness_challenges WHERE id=?", (cid,)).fetchone()
        if not r or r["user_id"] != user_id or r["purpose"] != purpose:
            raise FaceError("BAD_CHALLENGE", "Invalid verification session. Please start again.")
        if r["used_at"]:
            security_event("CHALLENGE_REPLAY", user_id, {"challenge": cid})
            raise FaceError("BAD_CHALLENGE", "Verification session already used. Please start again.")
        now = utcnow()
        if now > parse_iso(r["expires_at"]):
            raise FaceError("EXPIRED", "Verification session expired. Please try again.")
        elapsed = (now - parse_iso(r["created_at"])).total_seconds()
        c.execute("UPDATE liveness_challenges SET used_at=? WHERE id=?", (iso(now), cid))  # single use, even if it fails
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return json.loads(r["steps_json"]), elapsed


def _consume_station_challenge(cid, device_id):
    c = db.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        r = c.execute("SELECT * FROM station_challenges WHERE id=?", (cid,)).fetchone()
        if not r or r["device_id"] != device_id:
            raise FaceError("BAD_CHALLENGE", "Invalid verification session. Please try again.")
        if r["used_at"]:
            security_event("CHALLENGE_REPLAY", None, {"challenge": cid}, device_id=device_id)
            raise FaceError("BAD_CHALLENGE", "Verification session already used. Please try again.")
        now = utcnow()
        if now > parse_iso(r["expires_at"]):
            raise FaceError("EXPIRED", "Verification session expired. Please try again.")
        elapsed = (now - parse_iso(r["created_at"])).total_seconds()
        c.execute("UPDATE station_challenges SET used_at=? WHERE id=?", (iso(now), cid))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return json.loads(r["steps_json"]), elapsed


# ---------------------------------------------------------------- per-frame checks
def single_face(img, want_embedding=True):
    faces = get_engine().analyze(img, want_embedding=want_embedding)
    if not faces:
        raise FaceError("NO_FACE", "No face detected")
    if len(faces) > 1 and faces[1].box[2] * faces[1].box[3] > 0.25 * faces[0].box[2] * faces[0].box[3]:
        raise FaceError("MULTIPLE_FACES", "More than one face in view")
    return faces[0]


def check_pose(face, pose, img_w):
    if face.score < setting_f("min_detection_score"):
        raise FaceError("LOW_QUALITY", "Face not clear enough")
    if face.box[2] / img_w < setting_f("min_face_width"):
        raise FaceError("TOO_FAR", "Move closer to the camera")
    if face.sharpness < setting_f("min_sharpness"):
        raise FaceError("BLURRY", "Image is blurry - hold still")
    thr, cmax = setting_f("yaw_turn_threshold"), setting_f("yaw_center_max")
    ok = {"center": abs(face.yaw) <= cmax, "left": face.yaw >= thr, "right": face.yaw <= -thr}[pose]
    if not ok:
        raise FaceError("WRONG_POSE", f"Expected pose '{pose}' was not shown")


def analyze_live(image_b64):
    """Lightweight per-frame guidance for the scanning UI (no identity, no embedding)."""
    engine_ready()
    img = decode_image(b64_to_bytes(image_b64))
    h, w = img.shape[:2]
    faces = get_engine().analyze(img, want_embedding=False)
    if not faces:
        return {"status": "NO_FACE", "faces": 0}
    f = faces[0]
    st = "FACE_DETECTED"
    if len(faces) > 1 and faces[1].box[2] * faces[1].box[3] > 0.25 * f.box[2] * f.box[3]:
        st = "MULTIPLE_FACES"
    elif f.box[2] / w < setting_f("min_face_width"):
        st = "TOO_FAR"
    elif f.score < setting_f("min_detection_score"):
        st = "POSITION"
    pub = f.to_public(w, h)
    pub.update({"status": st, "faces": len(faces)})
    return pub


def _run_liveness(steps, frames_b64, elapsed):
    """Validate all challenge frames; returns embeddings per step."""
    if len(frames_b64) != len(steps):
        raise FaceError("BAD_FRAMES", "Wrong number of frames")
    if elapsed < setting_f("min_challenge_seconds"):
        security_event("SPOOF_SUSPECTED", None, {"reason": "challenge completed implausibly fast", "elapsed": elapsed})
        raise FaceError("LIVENESS_FAILED", "Verification was too fast. Please follow the on-screen instructions.")
    require_pad = os.environ.get("CCE_REQUIRE_PAD") == "1"
    eng = get_engine()
    hashes, embs = set(), []
    for pose, b64 in zip(steps, frames_b64):
        raw = b64_to_bytes(b64)
        hsh = hashlib.sha256(raw).hexdigest()
        if hsh in hashes:  # a replayed/duplicated frame cannot satisfy two different steps
            raise FaceError("LIVENESS_FAILED", "Repeated image detected")
        hashes.add(hsh)
        img = decode_image(raw)
        face = single_face(img)
        try:
            check_pose(face, pose, img.shape[1])
        except FaceError as e:
            if e.code == "WRONG_POSE":
                raise FaceError("LIVENESS_FAILED", "Liveness check failed: head movement did not match the challenge")
            raise
        if eng.pad_available():
            p = eng.pad_real_probability(img, face)
            if p is not None and p < setting_f("pad_threshold"):
                raise FaceError("SPOOF", "Presentation attack suspected (screen/print)")
        elif require_pad:
            raise FaceError("ENGINE_NOT_READY", "Anti-spoof model required but missing", 503)
        embs.append(face.embedding)
    # all frames must be the same person
    ref = np.mean([e for e, p in zip(embs, steps) if p == "center"], axis=0)
    ref = ref / (np.linalg.norm(ref) + 1e-9)
    thr = setting_f("consistency_threshold")
    for e in embs:
        if cosine(ref, e) < thr:
            raise FaceError("LIVENESS_FAILED", "Frames do not belong to the same person")
    return embs, ref


# ---------------------------------------------------------------- templates
_cache = {"ver": None, "mat": None, "uids": None}


def _load_all_templates():
    ver = db.q1("SELECT COUNT(*) AS n, COALESCE(MAX(ft.id),0) AS m FROM face_templates ft JOIN users u ON u.id=ft.user_id WHERE u.active=1")
    key = (ver["n"], ver["m"])
    if _cache["ver"] == key:
        return _cache["mat"], _cache["uids"]
    rows = db.q("SELECT ft.user_id, ft.nonce, ft.ciphertext FROM face_templates ft JOIN users u ON u.id=ft.user_id WHERE u.active=1")
    mats, uids = [], []
    for r in rows:
        mats.append(security.decrypt_template(r["nonce"], r["ciphertext"], r["user_id"]))
        uids.append(r["user_id"])
    _cache.update(ver=key, mat=np.array(mats) if mats else np.zeros((0, 128), dtype=np.float32), uids=np.array(uids))
    return _cache["mat"], _cache["uids"]


def invalidate_cache():
    _cache["ver"] = None


def has_template(user_id):
    return bool(db.q1("SELECT 1 FROM face_templates WHERE user_id=?", (user_id,)))


def has_consent(user_id):
    return bool(db.q1("SELECT 1 FROM biometric_consents WHERE user_id=? AND withdrawn_at IS NULL", (user_id,)))


# ---------------------------------------------------------------- enrolment
def enroll(user, challenge_id, frames, actor):
    engine_ready()
    if not has_consent(user["id"]):
        raise FaceError("NO_CONSENT", "Biometric consent has not been recorded for this employee.", 403)
    steps, elapsed = _consume_challenge(challenge_id, user["id"], "ENROLL")
    embs, ref = _run_liveness(steps, frames, elapsed)
    mat, uids = _load_all_templates()
    thr = setting_f("match_threshold")
    for i, uid in enumerate(uids):
        if uid != user["id"] and cosine(ref, mat[i]) >= thr:
            security_event("DUPLICATE_ENROLMENT", user["id"], {"matches_user_id": int(uid)})
            raise FaceError("DUPLICATE_FACE", "This face is already registered to a different employee.", 409)
    c = db.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        c.execute("DELETE FROM face_templates WHERE user_id=?", (user["id"],))
        for pose, e in zip(steps, embs):
            nonce, ct = security.encrypt_template(e, user["id"])
            c.execute("INSERT INTO face_templates(user_id,pose,engine,nonce,ciphertext,created_at) VALUES(?,?,?,?,?,?)",
                      (user["id"], pose, get_engine().id, nonce, ct, iso(utcnow())))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    invalidate_cache()
    audit(actor["id"], "FACE_ENROLLED", "user", user["id"], {"poses": steps, "engine": get_engine().id})


def delete_templates(user_id, actor_id, reason):
    db.x("DELETE FROM face_templates WHERE user_id=?", (user_id,))
    invalidate_cache()
    audit(actor_id, "FACE_TEMPLATES_DELETED", "user", user_id, {"reason": reason})


# ---------------------------------------------------------------- identification at an attendance station (1:N)
def identify(device_id, challenge_id, frames):
    """Liveness first, then find WHICH enrolled employee this face is. Returns (user_row, score, second_best_score).
    Uncertain matches are refused: the best employee must clear the threshold AND beat every other employee by a margin."""
    engine_ready()
    steps, elapsed = _consume_station_challenge(challenge_id, device_id)
    embs, ref = _run_liveness(steps, frames, elapsed)
    mat, uids = _load_all_templates()
    if not len(uids):
        raise FaceError("NOT_RECOGNIZED", "Face not recognized")
    sims = mat @ ref
    best = {}
    for uid, sim in zip(uids.tolist(), sims.tolist()):
        if sim > best.get(uid, -1.0):
            best[uid] = sim
    ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)
    top_uid, top = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else -1.0
    if top < setting_f("match_threshold"):
        raise FaceError("NOT_RECOGNIZED", "Face not recognized")
    if len(ranked) > 1 and second >= setting_f("match_threshold") and top - second < setting_f("match_margin"):
        security_event("AMBIGUOUS_MATCH", top_uid, {"top": top, "second": second}, device_id=device_id)
        raise FaceError("NOT_RECOGNIZED", "Face not recognized")
    user = db.q1("SELECT * FROM users WHERE id=? AND active=1 AND role='employee'", (top_uid,))
    if not user:
        raise FaceError("NOT_RECOGNIZED", "Face not recognized")
    return user, float(top), float(second)
