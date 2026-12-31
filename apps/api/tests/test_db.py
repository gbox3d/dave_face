from concurrent.futures import ThreadPoolExecutor
import secrets
import stat
import tempfile
import unittest
from pathlib import Path
from threading import Barrier

import numpy as np
from cryptography.exceptions import InvalidTag

from dave_face import db
from tests.faces import frontal, stranger


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "gpu.db"
        self.key = Path(tmp.name) / "secret" / "template.key"
        self.store = db.Store(self.path, self.key)

    def test_restart_and_private_storage(self):
        vector = frontal().emb
        intro = "카메라를 개발합니다"
        self.store.create_user("p1", intro, vector, now=1.0)
        data = self.path.read_bytes()
        self.assertNotIn(vector.tobytes(), data)
        self.assertNotIn(intro.encode(), data)
        for path in (self.path, self.key):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        reopened = db.Store(self.path, self.key)
        uid, text, score = reopened.match(frontal(2).emb, 0.5)
        self.assertEqual((uid, text), ("p1", intro))
        self.assertGreater(score, 0.9)

    def test_reads_original_gpu_record_and_multi_angle_together_without_rewriting(self):
        # 0.2의 직렬화 형식을 고정해 현재 저장 코드와 독립적으로 검증한다.
        vector = frontal().emb
        nonce = secrets.token_bytes(12)
        intro = "안녕" * 100
        old = vector.astype("<f4").tobytes() + intro.encode()
        blob = nonce + self.store.cipher.encrypt(nonce, old, f"{db.MODEL}/old".encode())
        with self.store._db() as conn:
            conn.execute("INSERT INTO users VALUES ('old', 1, ?)", (blob,))
        vectors = np.stack([stranger(i) for i in range(10, 14)])
        self.store.create_user("new", "여러 방향", vectors, now=2)
        reopened = db.Store(self.path, self.key)
        self.assertEqual([p["template_mode"] for p in reopened.list_users()], ["multi_angle", "combined"])
        self.assertEqual(reopened.match(vector, .5)[:2], ("old", intro))
        with reopened._db() as conn:
            self.assertEqual(conn.execute("SELECT template FROM users WHERE user_id='old'").fetchone()[0], blob)
        self.assertEqual(reopened.match(vectors[0], .5)[:2], ("new", "여러 방향"))
        updated = reopened.update_user("new", new_id="renamed", introduction="수정")
        self.assertEqual(updated["template_mode"], "multi_angle")
        with reopened._db() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id='renamed'").fetchone()
        np.testing.assert_array_equal(reopened._open(row)[0], vectors)
        raw = self.path.read_bytes()
        for v in vectors:
            self.assertNotIn(v.tobytes(), raw)
        self.assertNotIn("수정".encode(), raw)
        self.assertTrue(reopened.delete_user("renamed"))
        self.assertIsNone(reopened.match(vectors[0], .5))

    def test_duplicate_cannot_change_template_introduction_or_timestamp(self):
        self.assertFalse(self.store.has_user("p1"))
        self.assertTrue(self.store.create_user("p1", "first", frontal().emb, now=1.0))
        self.assertTrue(self.store.has_user("p1"))
        original = self.store.list_users()
        self.assertFalse(self.store.create_user("p1", "second", stranger(), now=2.0))
        self.assertEqual(self.store.match(frontal().emb, 0.5)[:2], ("p1", "first"))
        self.assertIsNone(self.store.match(stranger(), 0.5))
        self.assertEqual(self.store.list_users(), original)
        self.assertTrue(self.store.delete_user("p1"))
        self.assertFalse(self.store.delete_user("p1"))
        self.assertFalse(self.store.has_user("p1"))
        self.assertIsNone(self.store.match(frontal().emb, 0.5))
        self.assertTrue(self.store.create_user("p1", "second", stranger(), now=3.0))

    def test_only_one_writer_can_claim_the_same_user_id(self):
        vector = frontal().emb
        start = Barrier(2)

        def submit(name):
            self.assertFalse(self.store.has_user("p1"))
            start.wait(timeout=5)
            return self.store.create_user("p1", name, vector, now=10.5)

        names = ("first", "second")
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, names))
        self.assertEqual(results.count(True), 1)
        saved, = self.store.list_users()
        self.assertEqual(saved["introduction"], names[results.index(True)])

    def test_rename_preserves_exact_vector_and_rebinds_it_to_new_id(self):
        vector = frontal().emb
        self.store.create_user("old", "기존 소개", vector, now=1.0)
        updated = self.store.update_user("old", new_id="new")
        self.assertFalse(self.store.has_user("old"))
        reopened = db.Store(self.path, self.key)
        self.assertEqual(reopened.list_users(), [updated])
        with reopened._db() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = 'new'").fetchone()
        self.assertEqual(reopened._open(row)[0].tobytes(), vector.tobytes())
        with self.assertRaises(InvalidTag):
            reopened._open({**row, "user_id": "old"})

    def test_concurrent_edits_to_same_version_have_one_winner(self):
        self.store.create_user("p1", "원본", frontal().emb, now=1.0)
        version = self.store.list_users()[0]["version"]
        start = Barrier(2)

        def update(intro):
            start.wait(timeout=5)
            try:
                return self.store.update_user("p1", introduction=intro, expected_version=version)
            except db.ProfileChanged:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(update, ("수정 1", "수정 2")))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(self.store.list_users(), [row for row in results if row])

    def test_missing_or_wrong_key_fails_without_overwriting_data(self):
        self.store.create_user("p1", "", frontal().emb, now=1.0)
        key = self.key.read_bytes()
        self.key.unlink()
        with self.assertRaises(FileNotFoundError):
            db.Store(self.path, self.key)
        self.assertFalse(self.key.exists())
        self.key.write_bytes(bytes(32))
        with self.assertRaises(InvalidTag):
            db.Store(self.path, self.key)
        self.key.write_bytes(key)
        self.assertEqual(db.Store(self.path, self.key).match(frontal().emb, 0.5)[0], "p1")


class AdminTokenTest(unittest.TestCase):
    def test_created_once_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "admin-token"
            first = db.admin_token(path)
            self.assertGreaterEqual(len(first), 40)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(db.admin_token(path), first)

    def test_empty_or_short_token_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "admin-token"
            for content in ("", "\n", "short-token"):
                with self.subTest(content=content):
                    path.write_text(content)
                    with self.assertRaises(RuntimeError):
                        db.admin_token(path)


if __name__ == "__main__":
    unittest.main()
