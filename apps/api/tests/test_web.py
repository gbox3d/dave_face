"""HTTP 계약 테스트 — StubEngine 이 프레임 분석 결과를 정해 준다. GPU 를 열지 않는다."""

from dataclasses import replace
from io import BytesIO
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from dave_face import __version__, web
from dave_face.db import Store
from dave_face.pipeline import Obs, Reject
from dave_face.web import MAX_FRAME_BYTES, ApiError, create_app
from tests.faces import frontal, stranger

TOKEN = "test-admin-token"
ADMIN = {"X-Admin-Token": TOKEN}
UI = {"X-Dave-UI": "1", "Sec-Fetch-Site": "same-origin"}
# 정면을 보고 한쪽으로 움직인 뒤 반대편으로 넘어가는 연속 촬영이다.
POSES = ["center"] + ["right"] * 8 + ["up_right", "center"] + ["left"] * 7


def scan(result=None, poses=POSES):
    if isinstance(result, Reject):
        return [result]
    base = result or frontal()
    return [replace(base, pose=pose) for pose in poses]


def jpeg(width=640, height=480, shade=90):
    return cv2.imencode(".jpg", np.full((height, width, 3), shade, dtype=np.uint8))[1].tobytes()


def png():
    return cv2.imencode(".png", np.zeros((480, 640, 3), dtype=np.uint8))[1].tobytes()


class StubEngine:
    def __init__(self):
        self.state = "ready"
        self.result = frontal()
        self.results = []      # 비어 있지 않으면 차례로 돌려준다
        self.calls = 0

    def status(self):
        return {"state": self.state, "model": web.MODEL}

    def analyze(self, frame):
        assert frame.ndim == 3 and frame.dtype == np.uint8
        self.calls += 1
        result = self.results.pop(0) if self.results else self.result
        if isinstance(result, Exception):
            raise result
        return result


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = StubEngine()
        self.store = Store(Path(self.tmp.name) / "gpu.db", Path(self.tmp.name) / "test.key")
        self.client = create_app(self.engine, self.store, TOKEN).test_client()

    def enroll(self, user_id="p1", headers=ADMIN, result=None, count=18, introduction="", prefix="api",
               results=None, images=None):
        data = {"user_id": user_id}
        if introduction is not None:
            data["introduction"] = introduction
        if images is None:
            images = [jpeg(shade=90 + i) for i in range(count)]
        data["frame"] = [(BytesIO(image), "frame.jpg") for image in images]
        with patch.object(self.engine, "results", scan(result) if results is None else results):
            return self.client.post(f"/{prefix}/enroll", data=data, headers=headers, content_type="multipart/form-data")

    def recognize(self, body=None, content_type="image/jpeg", result=None):
        if result is not None:
            self.engine.result = result
        return self.client.post("/api/recognize", data=jpeg() if body is None else body, content_type=content_type, headers=ADMIN)

    # --- 상태 ---------------------------------------------------------------
    def test_health_and_version(self):
        health = self.client.get("/api/health", headers=ADMIN)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json, {"ok": True, "name": "dave-face", "version": __version__,
                                       "state": "ready", "model": web.MODEL})
        self.assertEqual(health.headers["Cache-Control"], "no-store")
        self.assertEqual(health.headers["X-Content-Type-Options"], "nosniff")
        self.engine.state = "loading"
        self.assertEqual(self.client.get("/api/health", headers=ADMIN).status_code, 503)
        self.assertEqual(self.client.get("/api/version", headers=ADMIN).json, {"name": "dave-face", "version": __version__})

    def test_all_api_routes_require_one_valid_token(self):
        for rule in self.client.application.url_map.iter_rules():
            if not rule.rule.startswith("/api/"):
                continue
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                with self.subTest(method=method, path=rule.rule):
                    response = self.client.open(rule.rule.replace("<user_id>", "p1"), method=method)
                    self.assertEqual(response.status_code, 401)
                    self.assertIn("Bearer", response.headers["WWW-Authenticate"])
        for headers in ({"Authorization": "Basic " + TOKEN}, {"Authorization": "Bearer wrong"},
                        {**ADMIN, "Authorization": "Bearer wrong"}):
            self.assertEqual(self.client.get("/api/help", headers=headers).status_code, 401)
        self.assertEqual(self.client.get("/healthz").json, {"ok": True, "version": __version__})
        self.engine.state = "loading"
        self.assertEqual(self.client.get("/healthz").status_code, 503)

    def test_ui_enroll_and_recognize_without_access_to_account_management(self):
        self.assertEqual(self.client.get("/ui/status", headers=UI).json["ok"], True)
        self.assertEqual(self.client.get("/ui/help", headers=UI).mimetype, "text/markdown")
        response = self.enroll(prefix="ui", headers=UI, introduction="연구원")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/ui/users", headers=UI).status_code, 404)
        self.assertEqual(self.client.patch("/ui/users/p1", headers=UI, json={"user_id": "p2"}).status_code, 404)
        self.assertEqual(self.client.delete("/ui/users/p1", headers=UI).status_code, 404)
        for headers in (UI, {**UI, "Authorization": "Bearer wrong"}):
            self.assertEqual(self.client.get("/api/users", headers=headers).status_code, 401)
            self.assertEqual(self.client.patch("/api/users/p1", headers=headers, json={"user_id": "p2"}).status_code, 401)
            self.assertEqual(self.client.delete("/api/users/p1", headers=headers).status_code, 401)
        match = self.client.post("/ui/recognize", data=jpeg(), content_type="image/jpeg", headers=UI)
        self.assertEqual((match.json["match"], match.json["introduction"]), ("p1", "연구원"))
        pair = self.client.post("/ui/compare", headers=UI, data={
            field: (BytesIO(jpeg()), field + ".jpg") for field in ("reference", "frame")})
        self.assertTrue(pair.json["same"])
        bearer = {"Authorization": "Bearer " + TOKEN}
        users = self.client.get("/api/users", headers=bearer)
        self.assertEqual(users.headers["Cache-Control"], "no-store")
        self.assertEqual(users.json, self.store.list_users())
        self.assertEqual(self.client.delete("/api/users/p1", headers=bearer).status_code, 204)
        self.assertEqual(self.store.list_users(), [])

    def test_ui_cannot_replace_api_auth_or_rotate_tokens(self):
        for path in ("help", "access", "users", "health", "version"):
            self.assertEqual(self.client.get("/api/" + path, headers=UI).status_code, 401)
        self.assertEqual(self.client.post("/ui/token/reset", headers=UI, json={}).status_code, 404)
        self.assertEqual(self.client.post("/api/token/reset", headers=UI, json={}).status_code, 401)
        for headers in ({}, ADMIN, {"X-Dave-UI": "1"}, {**UI, "Sec-Fetch-Site": "cross-site"},
                        {**UI, "Origin": "https://other.example"}, {**UI, "CF-Connecting-IP": "203.0.113.5"},
                        {**UI, "Host": "wrong.example"}, {**UI, "X-Real-IP": "192.0.2.1"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.get("/ui/users", headers=headers).status_code, 403)
                self.assertEqual(self.client.post("/ui/recognize", headers=headers).status_code, 403)
        self.assertEqual(self.engine.calls, 0)

    def test_remote_ui_checks_current_workgate_session(self):
        headers = {**UI, "X-Forwarded-Prefix": "/dave-face", "Origin": "https://test.example"}
        def access():
            return self.client.get("/ui/status", base_url="https://test.example", headers=headers).status_code
        self.assertEqual(access(), 403)
        self.client.set_cookie("wg_token", "a" * 48, domain="test.example")
        with patch.object(web, "HTTPConnection") as connection:
            reply = connection.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{"authenticated":true}'
            self.assertEqual(access(), 200)
            connection.return_value.request.assert_called_once_with(
                "GET", "/api/auth", headers={"Cookie": "wg_token=" + "a" * 48})
            self.assertEqual(self.client.get("/ui/users", base_url="https://test.example", headers=headers).status_code, 404)
            self.assertEqual(self.client.delete("/ui/users/p1", base_url="https://test.example", headers=headers).status_code, 404)
            lan = {"X-Dave-UI": "1", "X-Forwarded-Prefix": "/dave-face"}
            self.assertEqual(self.client.get("/ui/help", base_url="http://test.example", headers=lan).status_code, 200)
            self.assertEqual(self.client.get("/ui/users", base_url="http://test.example", headers=lan).status_code, 403)
            for body in (b'{"authenticated":false}', b'{"authenticated":"true"}', b'bad JSON'):
                reply.read.return_value = body
                self.assertEqual(access(), 403)
            connection.return_value.request.side_effect = TimeoutError()
            self.assertEqual(access(), 403)
            self.assertEqual(self.client.get("/api/users", headers=headers,
                                             base_url="https://test.example").status_code, 401)

    def test_workgate_rotates_file_and_revokes_old_token(self):
        with patch.object(web, "LOCALFILES", Path(self.tmp.name)):
            client = create_app(self.engine, self.store).test_client()
            path = Path(self.tmp.name) / "admin-token"
            old = path.read_text().strip()
            header = {"Authorization": "Bearer " + old}
            self.assertEqual(client.get("/api/help", headers=header).status_code, 200)
            self.assertEqual(client.post("/api/token/reset", headers={**header, "X-Forwarded-Prefix": "/dave-face"},
                                         json={}).status_code, 403)
            self.assertEqual(client.post("/api/token/reset", headers=header, json={"token": "given"}).status_code, 400)
            with patch("dave_face.db.os.replace", side_effect=OSError("write failed")):
                with self.assertLogs("dave_face.web", level="ERROR"):
                    self.assertEqual(client.post("/api/token/reset", headers=header, json={}).status_code, 500)
            self.assertTrue(path.read_text().strip() == old)
            reset = client.post("/api/token/reset", headers=header, json={})
            self.assertEqual((reset.status_code, reset.data), (204, b""))
            new = path.read_text().strip()
            self.assertTrue(len(new) >= 32 and new != old)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(client.get("/api/access", headers=header).status_code, 401)
            self.assertEqual(client.get("/api/users", headers=header).status_code, 401)
            self.assertEqual(client.delete("/api/users/p1", headers=header).status_code, 401)
            self.assertEqual(client.post("/api/token/reset", headers=header, json={}).status_code, 401)
            for current in (client, create_app(self.engine, self.store).test_client()):
                self.assertEqual(current.get("/api/access", headers={"X-Admin-Token": new}).status_code, 204)

    def test_authenticated_api_guide_covers_routes_and_does_not_expose_credentials(self):
        self.engine.state = "loading"
        response = self.client.get("/api/help", headers={"Authorization": "Bearer " + TOKEN})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/markdown")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        help_text = response.get_data(as_text=True)
        for rule in self.client.application.url_map.iter_rules():
            if rule.rule.startswith("/api/"):
                for method in rule.methods - {"HEAD", "OPTIONS"}:
                    self.assertIn(f"{method} {rule.rule}", help_text)
        for detail in ("X-Admin-Token", "/dave-face/api/help", "image/jpeg", "introduction", "ambiguous", "multiple_faces"):
            self.assertIn(detail, help_text)
        self.assertNotIn(TOKEN, help_text)
        self.assertEqual(self.engine.calls, 0)
        self.assertEqual(self.client.get("/api/users").status_code, 401)

    # --- 등록 안내와 등록 ------------------------------------------------------
    def test_enroll_check_preserves_auth_and_rejects_invalid_jpegs(self):
        for prefix, headers, denied in (("api", ADMIN, 401), ("ui", UI, 403)):
            path = f"/{prefix}/enroll/check"
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, data=jpeg(), content_type="image/jpeg").status_code, denied)
                self.assertEqual(self.client.post(path, data=jpeg(), headers=headers).status_code, 415)
                response = self.client.post(path, data=png(), content_type="image/jpeg", headers=headers)
                self.assertEqual((response.status_code, response.json), (422, {"error": "invalid_frame"}))
        self.assertEqual(self.engine.calls, 0)

    def test_enroll_check_only_returns_guidance_without_matching_or_saving(self):
        with patch.object(self.store, "match", side_effect=AssertionError("enroll check matched a face")):
            for prefix, headers in (("api", ADMIN), ("ui", UI)):
                for result, expected in ((frontal(), {"status": "ready", "pose": "center"}),
                                         (Obs(frontal().emb, pose="down_left"), {"status": "ready", "pose": "down_left"}),
                                         (Obs(frontal().emb, guide="move_closer"), {"status": "move_closer"}),
                                         (Reject("no_face"), {"status": "no_face"}),
                                         (Reject("multiple_faces"), {"status": "multiple_faces"})):
                    with self.subTest(prefix=prefix, expected=expected):
                        self.engine.result = result
                        calls = self.engine.calls
                        reply = self.client.post(f"/{prefix}/enroll/check", data=jpeg(),
                                                 content_type="image/jpeg", headers=headers)
                        self.assertEqual((reply.status_code, reply.json), (200, expected))
                        self.assertEqual(reply.headers["Cache-Control"], "no-store")
                        self.assertEqual(self.engine.calls, calls + 1)
        self.assertEqual(self.store.list_users(), [])

    def test_enroll_check_multipart_uses_the_reference_and_returns_only_guidance(self):
        base = replace(frontal(), pose_offset=(.06, 0))
        sample = replace(frontal(), pose_offset=(-.02, 0))
        cases = (
            (base, sample, {"status": "ready", "pose": "left"}),
            (base, Obs(stranger()), {"status": "face_changed"}),
            (base, Reject("no_face"), {"status": "no_face"}),
            (base, replace(sample, guide="too_dark"), {"status": "too_dark"}),
            (Reject("multiple_faces"), sample, {"status": "multiple_faces"}),
            (replace(base, guide="blurry"), sample, {"status": "blurry"}),
            (replace(base, pose="up"), sample, {"status": "face_forward"}),
        )
        for prefix, headers in (("api", ADMIN), ("ui", UI)):
            for reference, current, expected in cases:
                with self.subTest(prefix=prefix, expected=expected):
                    self.engine.results = [reference, current]
                    response = self.client.post(f"/{prefix}/enroll/check", headers=headers, data={
                        "reference": (BytesIO(jpeg()), "ref.jpg"), "frame": (BytesIO(jpeg(shade=100)), "frame.jpg")})
                    self.assertEqual((response.status_code, response.json), (200, expected))
        self.assertEqual(self.store.list_users(), [])

    def test_enroll_check_multipart_requires_one_reference_and_one_frame(self):
        for field, missing in (("reference", "frame"), ("frame", "reference")):
            response = self.client.post("/api/enroll/check", headers=ADMIN, data={field: (BytesIO(jpeg()), "a.jpg")})
            self.assertEqual((response.status_code, response.json), (422, {"error": "frame_missing", "field": missing}))
        response = self.client.post("/api/enroll/check", headers=ADMIN, data={
            "reference": (BytesIO(jpeg()), "ref.jpg"), "frame": [(BytesIO(jpeg()), name) for name in ("a", "b")]})
        self.assertEqual((response.status_code, response.json["error"]), (422, "invalid_frame_count"))
        self.assertEqual(self.engine.calls, 0)

    def test_enroll_requires_admin_token(self):
        self.assertEqual(self.enroll(headers={}).status_code, 401)
        self.assertEqual(self.enroll(headers={"X-Admin-Token": "wrong"}).status_code, 401)
        self.assertEqual(self.client.get("/api/users").status_code, 401)
        self.assertEqual(self.client.delete("/api/users/p1").status_code, 401)
        self.assertEqual(self.client.post("/api/recognize", data=jpeg(), content_type="image/jpeg").status_code, 401)
        self.assertEqual(self.client.post("/api/compare").status_code, 401)
        self.assertEqual(self.client.get("/api/access").status_code, 401)
        self.assertEqual(self.client.get("/api/access", headers=ADMIN).status_code, 204)
        self.assertEqual(self.engine.calls, 0)

    def test_enroll_list_and_delete(self):
        response = self.enroll("사용자_A", introduction="  연구원입니다.  ")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"user_id": "사용자_A", "introduction": "연구원입니다.", "replaced": False})
        users = self.client.get("/api/users", headers=ADMIN).json
        self.assertEqual(len(users), 1)
        self.assertEqual(set(users[0]), {"user_id", "created_at", "introduction", "version", "template_mode"})
        self.assertEqual(users[0]["template_mode"], "multi_angle")
        self.assertRegex(users[0]["version"], r"^[0-9a-f]{24}$")
        self.assertEqual(users[0]["introduction"], "연구원입니다.")
        self.assertEqual(self.client.delete("/api/users/사용자_A", headers=ADMIN).status_code, 204)
        self.assertEqual(self.client.delete("/api/users/사용자_A", headers=ADMIN).status_code, 404)
        self.assertEqual(self.client.delete("/api/users/Bad%20ID", headers=ADMIN).status_code, 422)
        self.assertIsNone(self.recognize().json["match"])

    def test_admin_can_edit_intro_and_id_without_changing_face_or_creation_time(self):
        self.store.create_user("p1", "원래 소개", frontal().emb, now=1.0)
        headers = {"Authorization": "Bearer " + TOKEN}
        first, = self.client.get("/api/users", headers=headers).json
        updated = self.client.patch("/api/users/p1", headers={**headers, "If-Match": f'"{first["version"]}"'},
                                    json={"introduction": "  새 소개  ", "user_id": "변경_ID"})
        self.assertEqual(updated.status_code, 200)
        self.assertNotEqual(updated.json["version"], first["version"])
        self.assertEqual(updated.json, {"user_id": "변경_ID", "introduction": "새 소개", "created_at": 1.0,
                                        "version": updated.json["version"], "template_mode": "combined"})
        self.assertEqual(self.client.get("/api/users", headers=headers).json, [updated.json])
        self.assertEqual(self.client.patch("/api/users/p1", headers=ADMIN,
                                           json={"user_id": "p2"}).status_code, 404)
        renamed = self.client.patch("/api/users/변경_ID", headers=ADMIN, json={"user_id": "p2"})
        self.assertEqual((renamed.json["user_id"], renamed.json["introduction"]), ("p2", "새 소개"))
        cleared = self.client.patch("/api/users/p2", headers=ADMIN, json={"introduction": ""})
        self.assertEqual((cleared.json["user_id"], cleared.json["introduction"]), ("p2", ""))
        self.assertEqual(self.engine.calls, 0)
        self.assertEqual(self.recognize().json["match"], "p2")

    def test_admin_edit_never_overwrites_another_account_or_accepts_invalid_fields(self):
        self.store.create_user("p1", "A", frontal().emb, now=1.0)
        self.store.create_user("p2", "B", stranger(), now=2.0)
        original = self.store.list_users()
        for data, expected in (
            ({}, "invalid_update"), (["p2"], "invalid_update"),
            ({"user_id": "p3", "template": []}, "invalid_update"),
            ({"user_id": None}, "invalid_user_id"), ({"user_id": "bad id"}, "invalid_user_id"),
            ({"introduction": None}, "invalid_introduction"), ({"introduction": "a" * 201}, "invalid_introduction"),
            ({"introduction": "a\0b"}, "invalid_introduction"),
            ({"introduction": "\ud800"}, "invalid_introduction"),
        ):
            with self.subTest(data=data):
                response = self.client.patch("/api/users/p1", headers=ADMIN, data=json.dumps(data),
                                             content_type="application/json")
                self.assertEqual((response.status_code, response.json["error"]), (422, expected))
        collision = self.client.patch("/api/users/p1", headers=ADMIN, json={"user_id": "p2", "introduction": "C"})
        self.assertEqual((collision.status_code, collision.json), (409, {"error": "user_id_taken"}))
        self.assertEqual(self.store.list_users(), original)

    def test_stale_edit_or_delete_fails_even_when_id_is_reused(self):
        path = "/api/users/p1"
        self.store.create_user("p1", "A", frontal().emb, now=1.0)
        first, = self.client.get("/api/users", headers=ADMIN).json
        headers = {**ADMIN, "If-Match": f'"{first["version"]}"'}
        updated = self.client.patch(path, headers=headers, json={"introduction": "B"})
        self.assertEqual(updated.status_code, 200)

        def reject_stale(version_headers):
            original = self.store.list_users()
            for response in (self.client.patch(path, headers=version_headers, json={"introduction": "C"}),
                             self.client.delete(path, headers=version_headers)):
                self.assertEqual((response.status_code, response.json), (412, {"error": "profile_changed"}))
            self.assertEqual(self.store.list_users(), original)

        reject_stale(headers)
        reject_stale({**ADMIN, "If-Match": "*"})
        current = {**ADMIN, "If-Match": f'"{updated.json["version"]}"'}
        self.assertEqual(self.client.delete(path, headers=current).status_code, 204)
        reject_stale(current)
        self.store.create_user("p1", "새 계정", stranger(), now=1.0)
        reject_stale(current)

    def test_enroll_id_checks_one_id_without_exposing_profile_or_using_gpu(self):
        self.store.create_user("사용자_A", "비공개 소개", frontal().emb, now=1.0)
        for prefix, headers, denied in (("api", ADMIN, 401), ("ui", UI, 403)):
            path = f"/{prefix}/enroll/id"
            with self.subTest(prefix=prefix):
                self.assertEqual(self.client.post(path, json={"user_id": "new"}).status_code, denied)
                free = self.client.post(path, headers=headers, json={"user_id": "신규"})
                self.assertEqual((free.status_code, free.data), (204, b""))
                taken = self.client.post(path, headers=headers, json={"user_id": "사용자_A"})
                self.assertEqual((taken.status_code, taken.json), (409, {"error": "user_id_taken"}))
                self.assertEqual(taken.headers["Cache-Control"], "no-store")
                for payload in ({}, [], "key", {"user_id": "Bad ID"}, {"user_id": ["p1"]}):
                    reply = self.client.post(path, headers=headers, json=payload)
                    self.assertEqual((reply.status_code, reply.json["error"]), (422, "invalid_user_id"))
        self.assertEqual(self.engine.calls, 0)
        self.assertFalse(self.store.has_user("신규"))

    def test_enroll_always_rejects_used_id_even_for_admin_with_current_legacy_version(self):
        self.assertEqual(self.enroll(introduction="원본").status_code, 200)
        original = self.store.list_users()
        for prefix, headers in (("api", ADMIN), ("ui", UI)):
            for version in (None, "new", str(original[0]["created_at"])):
                with self.subTest(prefix=prefix, version=version):
                    extra = {"X-Enrollment-Version": version} if version else {}
                    reply = self.enroll(headers={**headers, **extra}, prefix=prefix,
                                        introduction="교체", result=Obs(stranger()))
                    self.assertEqual((reply.status_code, reply.json), (409, {"error": "user_id_taken"}))
        self.assertEqual(self.engine.calls, 18)
        self.assertEqual(self.store.list_users(), original)
        self.assertEqual(self.recognize().json["introduction"], "원본")
        self.assertIsNone(self.recognize(result=Obs(stranger())).json["match"])

    def test_id_claimed_during_analysis_is_preserved(self):
        original = self.engine.analyze

        def analyze(frame):
            if self.engine.calls == 0:
                self.store.create_user("p1", "먼저 등록한 사용자", stranger(), now=1.0)
            return original(frame)

        with patch.object(self.engine, "analyze", analyze):
            reply = self.enroll(introduction="뒤늦은 등록")
        self.assertEqual((reply.status_code, reply.json), (409, {"error": "user_id_taken"}))
        self.assertEqual(self.recognize(result=Obs(stranger())).json["introduction"], "먼저 등록한 사용자")

    def test_enroll_needs_exactly_one_face_and_valid_profile(self):
        for reason in ("no_face", "multiple_faces"):
            response = self.enroll(result=Reject(reason))
            self.assertEqual((response.status_code, response.json["error"]), (422, reason))
        self.assertEqual(self.enroll(count=0).json["error"], "frame_missing")
        self.assertEqual(self.enroll(user_id="Bad ID").status_code, 422)
        self.assertEqual(self.enroll(introduction="가" * 201).json["error"], "invalid_introduction")
        self.assertEqual(self.client.get("/api/users", headers=ADMIN).json, [])
        self.assertEqual(self.engine.calls, 2)

    def test_enroll_rejects_single_jpeg_and_wrong_frame_counts_before_analysis(self):
        for prefix, headers in (("api", ADMIN), ("ui", UI)):
            with self.subTest(prefix=prefix):
                raw = self.client.post(f"/{prefix}/enroll", data=jpeg(), content_type="image/jpeg", headers=headers)
                self.assertEqual((raw.status_code, raw.json["error"]), (422, "invalid_frame_count"))
                for count in (1, 3, 9, 17, 19):
                    response = self.enroll(prefix=prefix, headers=headers, count=count, introduction=None)
                    self.assertEqual((response.status_code, response.json["error"]), (422, "invalid_frame_count"))
        self.assertEqual(self.enroll(count=19).status_code, 413)  # ID + 소개 + 사진 19장 = 21파트
        oversized = self.client.post("/api/enroll", headers=ADMIN, data=b"0" * (web.MAX_REQUEST_BYTES + 1),
                                     content_type="multipart/form-data; boundary=test-boundary")
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(self.engine.calls, 0)
        self.assertEqual(self.store.list_users(), [])

    def test_enroll_rejects_repeated_capture_before_analysis(self):
        first = [jpeg(shade=90 + i) for i in range(9)]
        second = [jpeg(shade=110 + i) for i in range(9)]
        for images in (first * 2, first + second[:-1] + [first[-1]]):
            response = self.enroll(images=images)
            self.assertEqual((response.status_code, response.json["error"]), (422, "duplicate_frame"))
        self.assertEqual(self.engine.calls, 0)
        self.assertEqual(self.store.list_users(), [])

    def test_enroll_continuous_scan_averages_all_eighteen_embeddings_through_api_and_ui(self):
        x, y = np.eye(2, 512, dtype=np.float32)
        for prefix, headers in (("api", ADMIN), ("ui", UI)):
            with self.subTest(prefix=prefix):
                # 양쪽 측면끼리는 0.28이지만 정면과는 각각 0.8이다.
                a, b = .8 * x + .6 * y, .8 * x - .6 * y
                vectors = [x] + [a] * 5 + [b] * 4 + [x] + [a] * 7
                results = [Obs(vector, pose=pose) for vector, pose in zip(vectors, POSES, strict=True)]
                calls = self.engine.calls
                response = self.enroll(prefix=prefix, headers=headers, introduction="새 소개", results=results)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json, {"user_id": "p1", "introduction": "새 소개", "replaced": False})
                self.assertEqual(self.engine.calls, calls + 18)
                # 18장 평균 방향은 (37, 12) / √1513이다.
                probe = Obs((37 * x + 12 * y) / np.sqrt(1513))
                match = self.recognize(result=probe).json
                self.assertEqual((match["match"], match["score"], match["introduction"]), ("p1", 1.0, "새 소개"))
                self.assertTrue(self.store.delete_user("p1"))

    def test_enroll_accepts_two_center_and_three_each_side_in_any_order_with_diagonals(self):
        poses = ["center", "up_right", "left", "down_right", "down_left", "up_left", "right", "center"]
        poses += ["up", "down"] * 5
        self.assertEqual(self.enroll(results=scan(poses=poses)).status_code, 200)

    def test_directional_means_rescue_side_probe_without_using_a_single_high_score(self):
        front, side, vertical = np.eye(3, 512, dtype=np.float32)
        left = .8 * front + .6 * side
        right = .8 * front - .6 * side
        up = .8 * front + .6 * vertical
        down = .8 * front - .6 * vertical
        poses = ["center", "up_left", "down_right", "left", "up_right", "down_left", "right", "center"]
        poses += ["up", "down"] * 5
        vectors = [front, left, right, left, right, left, right, front] + [up, down] * 5
        reply = self.enroll(results=[Obs(v, pose=p) for v, p in zip(vectors, poses, strict=True)])
        self.assertEqual(reply.status_code, 200)
        with self.store._db() as conn:
            row = conn.execute("SELECT * FROM users").fetchone()
        np.testing.assert_allclose(self.store._open(row)[0], [front, front, left, right], atol=1e-6)

        # 인식 사진의 방향을 몰라도 좌우를 모두 대조한다. 통합만으로는 0.4라서 기준 미달이다.
        for sign in (-1, 1):
            probe = .4 * front + sign * np.sqrt(.84) * side
            match = self.recognize(result=Obs(probe)).json
            self.assertEqual(match["match"], "p1")
            self.assertAlmostEqual(match["score"], (.4 + .32 + .6 * np.sqrt(.84)) / 2, places=4)
        # 왼쪽만 0.6인 경우 통합이 0이라 최종 점수는 0.3이다.
        self.assertIsNone(self.recognize(result=Obs(side)).json["match"])

        self.store.create_user("old", "기존", probe, now=1.0)
        conflict = self.recognize(result=Obs(probe)).json
        self.assertEqual(conflict["status"], "ambiguous")
        for key in ("match", "introduction", "score"):
            self.assertIsNone(conflict[key])

    def test_enroll_rejects_insufficient_coverage_and_preserves_previous_user(self):
        self.assertEqual(self.enroll(introduction="기존 소개").status_code, 200)
        for centers, left, right in ((18, 0, 0), (2, 16, 0), (2, 0, 16), (2, 2, 14), (2, 14, 2), (1, 9, 8)):
            with self.subTest(centers=centers, left=left, right=right):
                poses = ["center"] * centers + ["up_left"] * left + ["down_right"] * right
                reply = self.enroll("p2", results=scan(poses=poses))
                self.assertEqual((reply.status_code, reply.json["error"]), (422, "incomplete_scan"))
                self.assertEqual(self.recognize().json["introduction"], "기존 소개")

    def test_enroll_requires_front_first_and_uses_same_reference_for_all_other_frames(self):
        results = scan()
        results[0], results[1] = results[1], results[0]
        response = self.enroll(results=results)
        self.assertEqual((response.status_code, response.json["error"]), (422, "incomplete_scan"))

        # 절대 방향은 모두 정면이다. 첫 장을 기준으로 왼쪽과 오른쪽 각각 세 장을 확인한다.
        offsets = [.02] * 12 + [-.08] * 3 + [.12] * 3
        results = [replace(frontal(), pose_offset=(x, 0)) for x in offsets]
        response = self.enroll(results=results)
        self.assertEqual((response.status_code, response.json["replaced"]), (200, False))

    def test_enroll_checks_every_pose_against_center(self):
        x, y = np.eye(2, 512, dtype=np.float32)
        for index, pose in enumerate(POSES):
            with self.subTest(index=index, pose=pose):
                results = scan(Obs(x))
                results[index] = Obs(y, pose=pose)
                reply = self.enroll(results=results)
                self.assertEqual((reply.status_code, reply.json["error"]), (422, "face_changed"))
        self.assertEqual(self.store.list_users(), [])
        boundary = scan(Obs(x))
        boundary[-1] = Obs(.5 * x + np.sqrt(.75) * y, pose=POSES[-1])
        self.assertEqual(self.enroll(results=boundary, introduction=None).status_code, 200)

    def test_enroll_rejects_person_switch_mid_scan(self):
        x, y = np.eye(2, 512, dtype=np.float32)
        results = scan(Obs(x))[:9] + scan(Obs(y))[9:]
        response = self.enroll(results=results)
        self.assertEqual((response.status_code, response.json["error"]), (422, "face_changed"))
        self.assertEqual(self.store.list_users(), [])

    def test_enroll_guidance_required_for_all_eighteen_frames(self):
        too_far = Obs(frontal().emb, guide="move_closer", pose=POSES[-1])
        for result, reason in ((Reject("no_face"), "no_face"), (Reject("multiple_faces"), "multiple_faces"),
                               (too_far, "move_closer")):
            with self.subTest(reason=reason):
                response = self.enroll(prefix="ui", headers=UI, results=scan()[:-1] + [result])
                self.assertEqual((response.status_code, response.json), (422, {"error": reason, "field": "frame"}))
        self.assertEqual(self.store.list_users(), [])

    def test_large_upload_never_spools_to_disk(self):
        frame = jpeg() + b"0" * 600_000
        body = b'--test-boundary\r\nContent-Disposition: form-data; name="user_id"\r\n\r\ntest\r\n'
        for image in [frame] + [jpeg(shade=i) for i in range(17)]:
            body += (b'--test-boundary\r\nContent-Disposition: form-data; name="frame"; filename="a.jpg"\r\n'
                     b"Content-Type: image/jpeg\r\n\r\n" + image + b"\r\n")
        body += b"--test-boundary--\r\n"
        self.engine.results = scan()
        with patch("tempfile.TemporaryFile", side_effect=AssertionError("disk upload")):
            response = self.client.post("/api/enroll", headers=ADMIN, data=body,
                                        content_type="multipart/form-data; boundary=test-boundary")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(frame[:2048], self.store.path.read_bytes())

    def test_recognize_returns_only_the_match(self):
        self.assertIsNone(self.recognize().json["match"])
        self.enroll("p1", result=frontal(), introduction="안녕하세요.")
        self.enroll("p2", result=Obs(stranger(5)), introduction="다른 사람")
        reply = self.recognize(result=frontal(7)).json
        self.assertEqual(reply["status"], "ok")
        self.assertGreater(reply["score"], 0.9)
        self.assertEqual((reply["match"], reply["threshold"]), ("p1", web.MATCH_THRESHOLD))
        self.assertEqual(reply["introduction"], "안녕하세요.")
        self.assertEqual(set(reply), {"status", "match", "introduction", "score", "threshold", "gpu_ms", "elapsed_ms"})
        for result in (Obs(stranger(9)), Reject("multiple_faces")):
            reply = self.recognize(result=result).json
            self.assertIsNone(reply["match"])
            self.assertIsNone(reply["introduction"])
            self.assertIsNone(reply["score"])

    def test_ambiguous_match_does_not_disclose_either_user(self):
        self.enroll("p1", introduction="first")
        self.enroll("p2", introduction="second")
        reply = self.recognize().json
        self.assertEqual(reply["status"], "ambiguous")
        for field in ("match", "score", "introduction"):
            self.assertIsNone(reply[field])
        self.client.delete("/api/users/p1", headers=ADMIN)
        self.assertEqual(self.recognize().json["match"], "p2")

    def test_no_match_when_score_rounds_up_to_threshold(self):
        self.enroll(result=Obs(np.eye(1, 512, dtype=np.float32)[0]))
        probe = np.zeros(512, np.float32)
        probe[:2] = [0.49999, np.sqrt(1 - 0.49999 ** 2)]
        self.assertIsNone(self.recognize(result=Obs(probe)).json["match"])

    def test_recognize_reports_no_face_and_errors(self):
        reply = self.recognize(result=Reject("no_face")).json
        self.assertEqual(reply["status"], "no_face")
        self.assertNotIn("scores", reply)
        calls = self.engine.calls
        self.assertEqual(self.recognize(content_type="application/octet-stream").status_code, 415)
        self.assertEqual(self.recognize(body=b"\xff\xd8" + b"0" * MAX_FRAME_BYTES).status_code, 413)
        self.assertEqual(self.recognize(body=png()).status_code, 422)
        self.assertEqual(self.recognize(body=jpeg(200, 150)).status_code, 422)
        self.assertEqual(self.recognize(body=jpeg(1920, 2)).status_code, 422)
        self.assertEqual(self.recognize(body=b"not an image").status_code, 422)
        self.assertEqual(self.engine.calls, calls)  # 잘못된 프레임은 엔진에 닿지 않는다

    def compare(self, first, second):
        self.engine.results = [first, second]
        data = {key: (BytesIO(jpeg()), key + ".jpg") for key in ("reference", "frame")}
        return self.client.post("/api/compare", data=data, headers=ADMIN)

    def test_compare_without_exporting_or_saving_vectors(self):
        a = self.compare(frontal(), frontal(1)).json
        self.assertTrue(a["same"])
        self.assertGreater(a["score"], 0.9)
        self.assertEqual(set(a), {"score", "status", "threshold", "same", "gpu_ms", "elapsed_ms"})
        self.assertFalse(self.compare(frontal(), Obs(stranger())).json["same"])
        self.assertEqual(self.client.post("/api/embed", headers=ADMIN).status_code, 404)
        self.assertEqual(self.client.get("/api/users", headers=ADMIN).json, [])

    def test_compare_reports_rejected_field(self):
        ref = self.compare(Reject("multiple_faces"), frontal())
        self.assertEqual(ref.status_code, 422)
        self.assertEqual(ref.json, {"error": "multiple_faces", "field": "reference"})
        probe = self.compare(frontal(), Reject("no_face"))
        self.assertEqual(probe.json, {"error": "no_face", "field": "frame"})

    def test_busy_and_unexpected_errors(self):
        self.engine.results = [ApiError(503, {"error": "busy"})]
        response = self.recognize()
        self.assertEqual((response.status_code, response.json["error"]), (503, "busy"))
        self.engine.results = [RuntimeError("secret backend details")]
        with self.assertLogs("dave_face.web", level="ERROR") as logs:
            response = self.recognize()
        self.assertEqual((response.status_code, response.json), (500, {"error": "internal"}))
        self.assertNotIn("secret", response.get_data(as_text=True) + " ".join(logs.output))

    def test_request_size_limit(self):
        response = self.client.post("/api/recognize", data=b"0" * (web.MAX_REQUEST_BYTES + 1),
                                    content_type="image/jpeg", headers=ADMIN)
        self.assertEqual(response.status_code, 413)


class StaticTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name) / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text('<div id="root"></div>')
        (dist / "help.html").write_text('<div id="root" data-page="help"></div>')
        (dist / "admin.html").write_text('<div id="root" data-page="admin"></div>')
        (dist / "accounts.html").write_text('<div id="root" data-page="accounts"></div>')
        (dist / "compare.html").write_text('<div id="root" data-page="compare"></div>')
        (dist / "assets" / "index-abc.js").write_text("console.log(1)")
        patcher = patch.object(web, "WEB_DIST", dist)
        patcher.start()
        self.addCleanup(patcher.stop)
        store = Store(Path(tmp.name) / "db.sqlite", Path(tmp.name) / "test.key")
        self.client = create_app(StubEngine(), store, TOKEN).test_client()

    def test_pages_and_assets(self):
        with self.client.get("/") as index:
            self.assertEqual(index.status_code, 200)
            self.assertIn(b'id="root"', index.data)
            self.assertEqual(index.headers["Cache-Control"], "no-cache")
        with self.client.get("/admin") as admin:
            self.assertEqual(admin.status_code, 200)
            self.assertIn(b'data-page="admin"', admin.data)
        with self.client.get("/help") as help_page:
            self.assertEqual(help_page.status_code, 200)
            self.assertIn(b'data-page="help"', help_page.data)
        with self.client.get("/accounts") as accounts:
            self.assertEqual(accounts.status_code, 200)
            self.assertIn(b'data-page="accounts"', accounts.data)
        with self.client.get("/compare") as compare:
            self.assertEqual(compare.status_code, 200)
            self.assertIn(b'data-page="compare"', compare.data)
        with self.client.get("/assets/index-abc.js") as asset:
            self.assertEqual(asset.status_code, 200)

    def test_nothing_else_is_exposed(self):
        for path in ("/admin/", "/compare/", "/assets/../index.html", "/assets/..%2F..%2Fpyproject.toml", "/assets/missing.js",
                     "/localfiles/admin-token", "/models/onnx/glintr100.onnx", "/dave_face/web.py"):
            with self.subTest(path=path), self.client.get(path) as response:
                self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
