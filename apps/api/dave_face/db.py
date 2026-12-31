"""SQLite에는 ID, 등록 시각, 암호화한 특징 벡터와 자기소개만 둔다."""

import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .gpu import MODEL

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id TEXT PRIMARY KEY,
  created_at REAL NOT NULL,
  template BLOB NOT NULL);
"""
VECTOR_SIZE = 512
VECTOR_BYTES = VECTOR_SIZE * 4
# 암호화 전 형식. 기존 한 벡터와 소개(최대 200자)는 새 형식의 헤더와 벡터 4개보다 항상 짧다.
MULTI_HEADER = b"DFACE-M1"
MULTI_COUNT = 4  # 전체, 정면, 왼쪽, 오른쪽


def _write_secret(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _context(user_id):
    # 다른 사용자나 다른 모델에서 생성한 레코드를 그대로 쓸 수 없게 한다.
    return f"{MODEL}/{user_id}".encode()


class AmbiguousMatch(Exception):
    """일치 기준을 충족한 ID가 여러 개라서 한 명을 선택할 수 없다."""


class ProfileChanged(Exception):
    """관리자가 목록을 확인한 뒤 이 계정이 변경됐다."""


class UserIdTaken(Exception):
    """이미 사용 중인 ID로 변경할 수 없다."""


def _version(template):
    # 저장할 때마다 새로 난수 생성하는 AES-GCM nonce로 레코드의 버전을 구분한다.
    return template[:12].hex()


def _profile(user_id, created_at, template, vectors, introduction):
    return {"user_id": user_id, "created_at": created_at, "introduction": introduction,
            "version": _version(template), "template_mode": "multi_angle" if len(vectors) == MULTI_COUNT else "combined"}


def _score(probe, vectors):
    # 방향별 최고점만으로 사용자를 선택하지 않는다. 통합 점수보다 높을 때 차이의 절반만 반영한다.
    scores = vectors @ probe
    combined = float(scores[0])
    return (combined + float(scores.max())) / 2


def _for_change(conn, user_id, expected_version):
    # 읽은 레코드의 버전과 실제 적용 대상이 같도록 트랜잭션 안에서 잠근다.
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if expected_version is not None and (row is None or expected_version != _version(row["template"])):
        raise ProfileChanged
    return row


class Store:
    def __init__(self, path, key_path):
        self.path = Path(path)
        key_path = Path(key_path)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        with self._db() as conn:
            conn.executescript(SCHEMA)
            first = conn.execute("SELECT user_id, template FROM users LIMIT 1").fetchone()
        # 기존 DB의 키가 없거나 맞지 않으면 새 키로 덮어쓰지 않는다.
        if first is None and not key_path.exists():
            key_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _write_secret(key_path, AESGCM.generate_key(bit_length=256))
        self.cipher = AESGCM(key_path.read_bytes())
        if first:
            self._open(first)

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self.path)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA secure_delete = ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def _open(self, row):
        blob = row["template"]
        data = self.cipher.decrypt(blob[:12], blob[12:], _context(row["user_id"]))
        if len(data) >= len(MULTI_HEADER) + MULTI_COUNT * VECTOR_BYTES:
            if not data.startswith(MULTI_HEADER):
                raise ValueError("unknown face template format")
            offset, count = len(MULTI_HEADER), MULTI_COUNT
        else:
            offset, count = 0, 1
        vectors = np.frombuffer(data, dtype="<f4", count=VECTOR_SIZE * count, offset=offset)
        return vectors.reshape(count, VECTOR_SIZE), data[offset + count * VECTOR_BYTES:].decode()

    def _seal(self, user_id, introduction, embeddings):
        vectors = np.atleast_2d(np.asarray(embeddings, dtype="<f4"))
        if vectors.shape not in ((1, VECTOR_SIZE), (MULTI_COUNT, VECTOR_SIZE)):
            raise ValueError("invalid face template dimensions")
        header = MULTI_HEADER if len(vectors) == MULTI_COUNT else b""
        nonce = os.urandom(12)
        data = header + vectors.tobytes() + introduction.encode()
        return nonce + self.cipher.encrypt(nonce, data, _context(user_id))

    def has_user(self, user_id):
        with self._db() as conn:
            return conn.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone() is not None

    def create_user(self, user_id, introduction, embeddings, now):
        template = self._seal(user_id, introduction, embeddings)
        with self._db() as conn:
            # ID 확인 후 다른 스캔이 먼저 완료돼도 기존 레코드를 수정하지 않는다.
            return conn.execute("INSERT INTO users(user_id, created_at, template) VALUES (?, ?, ?) "
                                "ON CONFLICT(user_id) DO NOTHING", (user_id, now, template)).rowcount == 1

    def update_user(self, user_id, *, new_id=None, introduction=None, expected_version=None):
        with self._db() as conn:
            row = _for_change(conn, user_id, expected_version)
            if row is None:
                return None
            target = user_id if new_id is None else new_id
            if target != user_id and conn.execute("SELECT 1 FROM users WHERE user_id = ?", (target,)).fetchone():
                raise UserIdTaken
            vectors, previous_intro = self._open(row)
            intro = previous_intro if introduction is None else introduction
            # ID는 인증 데이터의 일부다. 이름이 바뀌면 같은 특징값을 새 ID로 다시 암호화한다.
            template = self._seal(target, intro, vectors)
            conn.execute("UPDATE users SET user_id = ?, template = ? WHERE user_id = ?", (target, template, user_id))
            return _profile(target, row["created_at"], template, vectors, intro)

    def match(self, embedding, threshold):
        """한 시점의 DB에서 조건을 충족한 등록자가 한 명일 때만 반환한다. 복호화한 벡터를 캐시하지 않는다."""
        match = None
        with self._db() as conn:
            for row in conn.execute("SELECT user_id, template FROM users"):
                vectors, intro = self._open(row)
                score = _score(embedding, vectors)
                if score >= threshold:
                    if match is not None:
                        raise AmbiguousMatch
                    match = (row["user_id"], intro, score)
        return match

    def list_users(self):
        with self._db() as conn:
            return [_profile(row["user_id"], row["created_at"], row["template"], *self._open(row))
                    for row in conn.execute("SELECT * FROM users ORDER BY user_id")]

    def delete_user(self, user_id, *, expected_version=None):
        with self._db() as conn:
            if _for_change(conn, user_id, expected_version) is None:
                return False
            return conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,)).rowcount > 0


def admin_token(path):
    """관리자 토큰을 읽는다. 없으면 만들어 0600 으로 저장한다 (WorkGate api-token 과 같은 방식).

    비었거나 짧은 토큰은 받지 않는다 — 빈 토큰은 헤더 없는 요청과 같아져 관리자 검사가 열린다.
    """
    path = Path(path)
    if not path.exists():
        _write_secret(path, (secrets.token_urlsafe(32) + "\n").encode())
    token = path.read_text().strip()
    if len(token) < 32:
        raise RuntimeError(f"admin token in {path} is empty or too short; delete the file to regenerate it")
    return token


def renew_admin_token(path):
    """새 토큰 기록이 끝난 뒤에만 기존 파일을 교체한다."""
    next_token = secrets.token_urlsafe(32)
    pending = path.with_name(f".{path.name}-{secrets.token_hex(8)}")
    try:
        _write_secret(pending, (next_token + "\n").encode())
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)
    return next_token
