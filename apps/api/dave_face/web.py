"""Dave Face REST API와 웹 페이지. GPU 추론은 전용 워커 스레드에서 실행한다."""

from __future__ import annotations

import atexit
from concurrent.futures import Future, TimeoutError
from contextlib import contextmanager
from hashlib import sha256
import hmac
from http.client import HTTPConnection, HTTPException as HTTPClientError
from io import BytesIO
import json
import logging
from pathlib import Path
from queue import Queue
import re
from threading import Lock, Semaphore, Thread
import time

import cv2
import numpy as np
from flask import Flask, Request, jsonify, request, send_from_directory
from PIL import Image, UnidentifiedImageError
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from . import __version__
from .db import AmbiguousMatch, ProfileChanged, Store, UserIdTaken, admin_token, renew_admin_token
from .gpu import MODEL, FaceGPU
from .pipeline import SCAN_POSES, FacePipeline, Reject, relative_pose

LOG = logging.getLogger(__name__)
NAME = "dave-face"
ROOT = Path(__file__).resolve().parents[3]
LOCALFILES = ROOT / "localfiles"
WEB_DIST = ROOT / "apps" / "web" / "dist"
MAX_REQUEST_BYTES = 3 * 1024 * 1024
MAX_FRAME_BYTES = 1024 * 1024
SCAN_FRAMES = 18
FRAME_SIDE = (240, 1920)          # JPEG 긴 변 허용 범위 (px). 짧은 변은 최소 120
MATCH_THRESHOLD = 0.5             # 등록 검사·사진 비교의 코사인 유사도와 등록자 판정 점수의 초기 기준
_USER_ID = re.compile(r"[가-힣A-Za-z0-9_-]{1,32}")


class MemoryRequest(Request):
    # Werkzeug의 기본 업로드 스트림은 큰 파일을 디스크로 옮긴다. 본문은 3 MiB로 제한한다.
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return BytesIO()


class ApiError(Exception):
    def __init__(self, status: int, payload: dict):
        super().__init__(payload.get("error"))
        self.status, self.payload = status, payload


@contextmanager
def _open_default_session():
    yield FacePipeline(FaceGPU())


class InferenceEngine:
    """워커가 모든 SDK 호출을 쥔다. 프레임은 한 번에 하나씩, 다음 요청은 슬롯을 잠깐 기다린다."""

    def __init__(self, *, session_factory=None, timeout=5, wait=1.0):
        self.timeout = timeout
        self.wait = wait
        self._factory = session_factory or _open_default_session
        self._lock = Lock()
        self._slot = Semaphore(1)
        self._state = "loading"
        self._closed = False
        self._jobs = Queue(maxsize=1)
        self._thread = Thread(target=self._work, name="dave-face-inference", daemon=True)
        self._thread.start()

    def status(self):
        with self._lock:
            return {"state": self._state, "model": MODEL}

    def analyze(self, frame):
        """BGR 프레임 -> Obs | Reject."""
        if not self._slot.acquire(timeout=self.wait):
            raise ApiError(503, {"error": "busy"})
        try:
            future = Future()
            with self._lock:
                if self._state != "ready" or self._closed:
                    raise ApiError(503, {"error": "busy" if self._state == "busy" else "unavailable",
                                         "state": self._state})
                self._state = "busy"
                self._jobs.put_nowait((frame, future))
            try:
                return future.result(timeout=self.timeout)
            except TimeoutError as error:
                # 워커는 지금 프레임을 끝낸 뒤에야 다음 것을 받는다.
                raise ApiError(504, {"error": "timeout"}) from error
        finally:
            self._slot.release()

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._state = "stopped"
            if self._jobs.empty():
                self._jobs.put_nowait(None)
        self._thread.join(timeout=10)

    def _work(self):
        try:
            with self._factory() as pipeline:
                with self._lock:
                    if self._closed:
                        return
                    self._state = "ready"
                while True:
                    job = self._jobs.get()
                    if job is None:
                        break
                    frame, future = job
                    try:
                        result, failure = pipeline.analyze(frame), None
                    except Exception as error:
                        LOG.error("Face analysis failed (%s)", type(error).__name__)
                        result, failure = None, ApiError(500, {"error": "inference"})
                    with self._lock:
                        self._state = "stopped" if self._closed else "ready"
                        closed = self._closed
                    if failure is not None:
                        future.set_exception(failure)
                    else:
                        future.set_result(result)
                    # 다음 작업을 기다리는 동안 마지막 원본과 특징값을 유지하지 않는다.
                    del job, frame, future, result, failure
                    if closed:
                        break
        except Exception as error:
            LOG.error("GPU initialization/shutdown failed (%s)", type(error).__name__)
            with self._lock:
                self._state = "stopped" if self._closed else "error"


def decode_jpeg(data: bytes):
    """JPEG 바이트 -> BGR 프레임. 형식·크기는 PIL 로 헤더만 먼저 확인한다."""
    if len(data) > MAX_FRAME_BYTES:
        raise ApiError(413, {"error": "frame_too_large", "max_bytes": MAX_FRAME_BYTES})
    try:
        with Image.open(BytesIO(data)) as image:
            if (image.format != "JPEG" or not FRAME_SIDE[0] <= max(image.size) <= FRAME_SIDE[1]
                    or min(image.size) < FRAME_SIDE[0] // 2):
                raise ValueError("not a JPEG within the size range")
    except (ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ApiError(422, {"error": "invalid_frame"}) from None
    frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise ApiError(422, {"error": "invalid_frame"})
    return frame


def _user_id(value):
    if not isinstance(value, str) or not _USER_ID.fullmatch(value):
        raise ApiError(422, {"error": "invalid_user_id", "pattern": _USER_ID.pattern})
    return value


def _introduction(value):
    if not isinstance(value, str) or len(value.strip()) > 200 or re.search(r"[\x00\ud800-\udfff]", value):
        raise ApiError(422, {"error": "invalid_introduction"})
    return value.strip()


def _expected_version():
    header = request.headers.get("If-Match")
    if header is None:
        return None
    if not re.fullmatch(r'"[0-9a-f]{24}"', header):
        raise ProfileChanged
    return header[1:-1]


def _workgate_session():
    # 인증 여부만 확인한다. WorkGate는 미인증일 때도 HTTP 200을 반환한다.
    cookie = request.cookies.get("wg_token", "")
    if not re.fullmatch(r"[A-Za-z0-9._~-]{16,256}", cookie):
        return False
    gate = HTTPConnection("127.0.0.1", 3008, timeout=2)
    try:
        gate.request("GET", "/api/auth", headers={"Cookie": "wg_token=" + cookie})
        reply = gate.getresponse()
        status = json.loads(reply.read(1024)) if reply.status == 200 else None
        return isinstance(status, dict) and status.get("authenticated") is True
    except (OSError, HTTPClientError, ValueError):
        return False
    finally:
        gate.close()


def _require_ui():
    # Host와 실제 연결을 함께 확인한다. HTTPS 터널도 이 호스트에서 nginx로 접속한다.
    headers = request.headers
    host = request.host.lower()
    local = (request.remote_addr in ("127.0.0.1", "::1")
             and re.fullmatch(r"(localhost|127\.0\.0\.1|\[::1\])(:[0-9]+)?", host)
             and headers.get("X-Real-IP", request.remote_addr) in ("127.0.0.1", "::1")
             and "CF-Connecting-IP" not in headers and "CF-Ray" not in headers)
    # 일부 LAN 브라우저는 평문 HTTP에서 Fetch Metadata를 생략한다. 세션이 있는 문서 열람만 허용한다.
    site = headers.get("Sec-Fetch-Site")
    guide = not local and request.path == "/ui/help" and site is None
    if (headers.get("X-Dave-UI") != "1"
            or (site != "same-origin" and not guide)
            or headers.get("Origin") not in (None, f"https://{host}", f"http://{host}")):
        raise ApiError(403, {"error": "same_origin_required"})
    if not local and (headers.get("X-Forwarded-Prefix") != "/dave-face" or not _workgate_session()):
        raise ApiError(403, {"error": "workgate_session_required"})


def create_app(engine=None, store=None, token=None):
    app = Flask(__name__, static_folder=None)
    app.request_class = MemoryRequest
    app.config.update(MAX_CONTENT_LENGTH=MAX_REQUEST_BYTES, MAX_FORM_PARTS=SCAN_FRAMES + 2)
    app.json.ensure_ascii = False
    if store is None or token is None:
        LOCALFILES.mkdir(mode=0o700, exist_ok=True)
    if store is None:
        store = Store(LOCALFILES / "auraface-v1.db", Path.home() / ".config/dave-face/template.key")
    token_file = LOCALFILES / "admin-token" if token is None else None
    if token_file is not None:
        token = admin_token(token_file)
    token_lock = Lock()
    if engine is None:
        engine = InferenceEngine()
        atexit.register(engine.close)
    app.extensions["inference_engine"] = engine

    @app.before_request
    def require_access():
        if request.path.startswith("/ui/"):
            return _require_ui()
        if not request.path.startswith("/api/"):
            return
        auth = request.headers.get("Authorization")
        supplied = request.headers.get("X-Admin-Token", "")
        if auth is not None:
            scheme, _, value = auth.partition(" ")
            supplied = value.strip() if scheme.lower() == "bearer" and not supplied else ""
        if not token or not hmac.compare_digest(supplied.encode(), token.encode()):
            raise ApiError(401, {"error": "unauthorized"})

    def page(name):
        response = send_from_directory(WEB_DIST, name)
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.path.startswith(("/api/", "/ui/")) or request.path == "/healthz":
            response.headers["Cache-Control"] = "no-store"
        if response.status_code == 401:
            response.headers["WWW-Authenticate"] = 'Bearer realm="dave-face"'
        return response

    @app.get("/")
    def index():
        return page("index.html")

    # 접두사 뒤(/dave-face/admin)에서도 ./assets/ 가 맞으려면 끝에 / 가 없어야 한다 — /admin/, /compare/ 는 404.
    @app.get("/admin")
    def admin():
        return page("admin.html")

    @app.get("/accounts")
    def accounts():
        return page("accounts.html")

    @app.get("/compare")
    def compare():
        return page("compare.html")

    @app.get("/assets/<path:name>")
    def assets(name):
        return send_from_directory(WEB_DIST / "assets", name)

    @app.get("/help")
    def help_page():
        return page("help.html")

    @app.get("/healthz")
    @app.get("/ui/status")
    def healthz():
        ok = engine.status()["state"] in ("ready", "busy")
        return jsonify(ok=ok, version=__version__), 200 if ok or request.path == "/ui/status" else 503

    @app.get("/api/help")
    @app.get("/ui/help")
    def api_help():
        guide = Path(__file__).with_name("api-help.md").read_text(encoding="utf-8")
        return app.response_class(guide, mimetype="text/markdown")

    @app.get("/api/health")
    def health():
        status = engine.status()
        ok = status["state"] in ("ready", "busy")
        return jsonify({"ok": ok, "name": NAME, "version": __version__, **status}), 200 if ok else 503

    @app.get("/api/version")
    def version():
        return jsonify({"name": NAME, "version": __version__})

    @app.get("/api/access")
    def access():
        return "", 204

    @app.post("/api/token/reset")
    def reset_token():
        nonlocal token
        # WorkGate는 같은 호스트의 포트로 직접 호출한 뒤 새 값을 파일에서 읽는다.
        if (token_file is None or request.remote_addr not in ("127.0.0.1", "::1")
                or "X-Forwarded-Prefix" in request.headers or "Authorization" not in request.headers):
            raise ApiError(403, {"error": "local_bearer_required"})
        if request.get_json(silent=True) != {}:
            raise ApiError(400, {"error": "empty_json_required"})
        with token_lock:
            require_access()  # 동시에 들어온 갱신 요청은 이전 토큰을 다시 쓰지 못한다.
            token = renew_admin_token(token_file)
        return "", 204

    def analyze_jpeg():
        if request.mimetype != "image/jpeg":
            raise ApiError(415, {"error": "use Content-Type: image/jpeg"})
        return engine.analyze(decode_jpeg(request.get_data(cache=False)))

    def analyze_file(file):
        return engine.analyze(decode_jpeg(file.read(MAX_FRAME_BYTES + 1)))

    def scan_pose(result, reference=None):
        if isinstance(result, Reject):
            return result.reason, None
        if result.guide != "ready":
            return result.guide, None
        if reference is None:
            return "ready", result.pose
        if float(reference.emb @ result.emb) < MATCH_THRESHOLD:
            return "face_changed", None
        return "ready", relative_pose(reference, result)

    def available_id(value):
        user_id = _user_id(value)
        if store.has_user(user_id):
            raise UserIdTaken
        return user_id

    @app.post("/api/enroll/id")
    @app.post("/ui/enroll/id")
    def enroll_id():
        data = request.get_json(silent=True)
        available_id(data.get("user_id") if isinstance(data, dict) else None)
        return "", 204

    @app.post("/api/enroll/check")
    @app.post("/ui/enroll/check")
    def enroll_check():
        reference = None
        if request.mimetype == "multipart/form-data":
            for field in ("reference", "frame"):
                if field not in request.files:
                    raise ApiError(422, {"error": "frame_missing", "field": field})
            if len(list(request.files.items(multi=True))) != 2:
                raise ApiError(422, {"error": "invalid_frame_count"})
            reference = analyze_file(request.files["reference"])
            status, pose = scan_pose(reference)
            if status != "ready":
                return jsonify(status=status)
            if pose != "center":
                return jsonify(status="face_forward")
            result = analyze_file(request.files["frame"])
        else:
            result = analyze_jpeg()
        status, pose = scan_pose(result, reference)
        return jsonify(status=status, pose=pose) if status == "ready" else jsonify(status=status)

    def analyze_scan(frames):
        # 첫 정면만 기준으로 삼는다. 대각선도 좌우 촬영에 포함하며 같은 방향의 연속 촬영을 허용한다.
        vectors, center, left, right = [], [], [], []
        reference = None
        for frame in frames:
            result = analyze_file(frame)
            status, pose = scan_pose(result, reference)
            if status != "ready":
                raise ApiError(422, {"error": status, "field": "frame"})
            if reference is None:
                if pose != "center":
                    raise ApiError(422, {"error": "incomplete_scan"})
                reference = result
            if pose == "center":
                center.append(result.emb)
            elif pose in ("left", "up_left", "down_left"):
                left.append(result.emb)
            elif pose in ("right", "up_right", "down_right"):
                right.append(result.emb)
            elif pose not in SCAN_POSES:
                raise ApiError(422, {"error": "incomplete_scan"})
            vectors.append(result.emb)
        if len(center) < 2 or len(left) < 3 or len(right) < 3:
            raise ApiError(422, {"error": "incomplete_scan"})
        # 전체 평균은 원본 18장에 같은 가중치를 준다. 위·아래 장면은 전체 평균에만 포함된다.
        means = np.stack([np.mean(group, axis=0) for group in (vectors, center, left, right)])
        return means / np.linalg.norm(means, axis=1, keepdims=True)

    @app.post("/api/enroll")
    @app.post("/ui/enroll")
    def enroll():
        frames = request.files.getlist("frame")
        if not frames and request.mimetype != "image/jpeg":
            raise ApiError(422, {"error": "frame_missing", "field": "frame"})
        if len(frames) != SCAN_FRAMES:
            raise ApiError(422, {"error": "invalid_frame_count"})
        user_id = available_id(request.form.get("user_id"))
        introduction = _introduction(request.form.get("introduction", ""))

        # MemoryRequest의 메모리 버퍼만 읽고, 같은 JPEG의 재사용 여부는 이 요청 안에서만 확인한다.
        if len({sha256(frame.stream.getbuffer()).digest() for frame in frames}) != SCAN_FRAMES:
            raise ApiError(422, {"error": "duplicate_frame"})
        templates = analyze_scan(frames)
        if not store.create_user(user_id, introduction, templates, time.time()):
            raise UserIdTaken
        return jsonify(user_id=user_id, introduction=introduction, replaced=False)

    @app.get("/api/users")
    def users():
        return jsonify(store.list_users())

    @app.patch("/api/users/<user_id>")
    def update_user(user_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data or data.keys() - {"user_id", "introduction"}:
            raise ApiError(422, {"error": "invalid_update"})
        updated = store.update_user(
            _user_id(user_id),
            new_id=_user_id(data["user_id"]) if "user_id" in data else None,
            introduction=_introduction(data["introduction"]) if "introduction" in data else None,
            expected_version=_expected_version(),
        )
        if updated is None:
            raise ApiError(404, {"error": "unknown_user"})
        return jsonify(updated)

    @app.delete("/api/users/<user_id>")
    def delete_user(user_id):
        if not store.delete_user(_user_id(user_id), expected_version=_expected_version()):
            raise ApiError(404, {"error": "unknown_user"})
        return "", 204

    @app.post("/api/recognize")
    @app.post("/ui/recognize")
    def recognize():
        started = time.monotonic()
        result = analyze_jpeg()
        reply = {"threshold": MATCH_THRESHOLD, "gpu_ms": round(result.gpu_ms, 1),
                 "status": "ok", "match": None, "introduction": None, "score": None}
        if isinstance(result, Reject):
            reply["status"] = result.reason
        else:
            try:
                match = store.match(result.emb, MATCH_THRESHOLD)
            except AmbiguousMatch:
                reply["status"] = "ambiguous"
            else:
                if match:
                    uid, intro, score = match
                    reply.update(match=uid, introduction=intro, score=round(score, 4))
        reply["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        return jsonify(reply)

    def comparison_frame(field):
        file = request.files.get(field)
        if file is None:
            raise ApiError(422, {"error": "frame_missing", "field": field})
        result = analyze_file(file)
        if isinstance(result, Reject):
            raise ApiError(422, {"error": result.reason, "field": field})
        return result

    @app.post("/api/compare")
    @app.post("/ui/compare")
    def compare_faces():
        started = time.monotonic()
        reference = comparison_frame("reference")
        frame = comparison_frame("frame")
        score = float(reference.emb @ frame.emb)
        return jsonify(status="ok", threshold=MATCH_THRESHOLD, same=score >= MATCH_THRESHOLD,
                       score=round(score, 4), gpu_ms=round(reference.gpu_ms + frame.gpu_ms, 1),
                       elapsed_ms=round((time.monotonic() - started) * 1000))

    @app.errorhandler(UserIdTaken)
    def user_id_taken(_error):
        return jsonify(error="user_id_taken"), 409

    @app.errorhandler(ProfileChanged)
    def profile_changed(_error):
        return jsonify(error="profile_changed"), 412

    @app.errorhandler(ApiError)
    def api_error(error):
        return jsonify(error.payload), error.status

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        return jsonify({"error": "request_too_large", "max_bytes": MAX_REQUEST_BYTES}), 413

    @app.errorhandler(Exception)
    def unexpected(error):
        if isinstance(error, HTTPException):
            return error
        LOG.error("Request failed (%s)", type(error).__name__)
        return jsonify({"error": "internal"}), 500

    return app
