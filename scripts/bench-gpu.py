"""정면과 좌우를 촬영한 사진 18장으로 CUDA 추론·등록·구분·삭제를 임시 DB에서 점검한다."""

import argparse
from io import BytesIO
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import cv2
import numpy as np
from werkzeug.datastructures import FileStorage
from werkzeug.test import encode_multipart

from dave_face.db import Store
from dave_face.web import FRAME_SIDE, MAX_REQUEST_BYTES, SCAN_FRAMES, InferenceEngine, create_app

SCAN_FRAME_LIMIT = 160 * 1024


def read_frame(path):
    try:
        frame = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    except (OSError, cv2.error):
        frame = None
    if frame is None:
        raise SystemExit("입력 사진을 읽을 수 없습니다.")
    return frame


def jpeg(frame, *, scale=1.0):
    h, w = frame.shape[:2]
    scale = min(1280 / max(h, w), 1.0) * scale
    size = (round(w * scale), round(h * scale))
    if max(size) < FRAME_SIDE[0] or min(size) < FRAME_SIDE[0] // 2:
        raise SystemExit("사진이 너무 작습니다. 축소 후 긴 변 240px, 짧은 변 120px 이상이어야 합니다.")
    if size != (w, h):
        frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    while True:
        for quality in (85, 70, 50):
            ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok and encoded.size <= SCAN_FRAME_LIMIT:
                return encoded.tobytes()
        size = (round(size[0] * 0.75), round(size[1] * 0.75))
        if max(size) < FRAME_SIDE[0] or min(size) < FRAME_SIDE[0] // 2:
            break
        frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    raise SystemExit("JPEG 용량 제한을 초과했습니다. 사진 해상도를 낮추세요.")


def upload(data):
    return FileStorage(BytesIO(data), filename="frame.jpg", content_type="image/jpeg")


def post_multipart(client, path, headers, fields):
    # Flask 테스트 클라이언트가 큰 multipart 본문을 임시 파일로 옮기지 않도록 메모리에서 인코딩한다.
    boundary, body = encode_multipart(fields)
    if len(body) > MAX_REQUEST_BYTES:
        raise SystemExit("등록 요청이 3 MiB를 초과했습니다.")
    return client.post(path, headers=headers, data=body, content_type=f"multipart/form-data; boundary={boundary}")


def enroll(client, headers, frames):
    if len(frames) != SCAN_FRAMES or len(set(frames)) != SCAN_FRAMES:
        raise SystemExit("서로 다른 사진 18장이 필요합니다. 같은 JPEG를 다시 사용할 수 없습니다.")
    reference = frames[0]
    for index, frame in enumerate(frames):
        if index == 0:
            response = client.post("/api/enroll/check", data=reference, headers=headers, content_type="image/jpeg")
        else:
            response = post_multipart(client, "/api/enroll/check", headers, {
                "reference": upload(reference), "frame": upload(frame),
            })
        result = response.get_json(silent=True) or {}
        if response.status_code != 200 or result.get("status") != "ready":
            raise SystemExit(f"{index + 1}번째 사진이 등록 조건을 충족하지 않습니다.")
        if index == 0 and result.get("pose") != "center":
            raise SystemExit("첫 번째 사진은 정면이어야 합니다.")

    response = post_multipart(client, "/api/enroll", headers, {
        "user_id": "qa", "introduction": "테스트", "frame": [upload(frame) for frame in frames],
    })
    if response.status_code != 200:
        if (response.get_json(silent=True) or {}).get("error") == "incomplete_scan":
            raise SystemExit("첫 장을 포함해 정면 최소 2장과 좌우 각각 최소 3장이 필요합니다.")
        raise SystemExit(f"18장 등록 실패 (HTTP {response.status_code})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", nargs=SCAN_FRAMES, required=True, type=Path, metavar="사진",
                        help="첫 장은 정면. 같은 사람의 정면 최소 2장과 좌우 각각 최소 3장을 포함해 총 18장 입력")
    parser.add_argument("--other", required=True, type=Path, metavar="사진", help="다른 사람의 사진 한 장")
    args = parser.parse_args()
    first = read_frame(args.scan[0])
    probe = jpeg(first, scale=0.8)
    other = jpeg(read_frame(args.other))
    frames = [jpeg(first)]
    frames.extend(jpeg(read_frame(path)) for path in args.scan[1:])
    with TemporaryDirectory() as directory:
        root = Path(directory)
        engine = InferenceEngine()
        try:
            store = Store(root / "test.db", root / "test.key")
            client = create_app(engine, store, "gpu-smoke-test").test_client()
            headers = {"X-Admin-Token": "gpu-smoke-test"}
            deadline = monotonic() + 60
            while engine.status()["state"] == "loading" and monotonic() < deadline:
                sleep(0.1)
            if engine.status()["state"] != "ready":
                raise SystemExit("GPU 초기화 실패")

            def recognize(data, expected):
                response = client.post("/api/recognize", data=data, headers=headers, content_type="image/jpeg")
                result = response.json
                if response.status_code != 200 or result["status"] != "ok" or result["match"] != expected:
                    raise SystemExit("인식 결과 불일치")
                return result

            enroll(client, headers, frames)
            replies = [recognize(probe, "qa") for _ in range(20)]
            recognize(other, None)
            if client.delete("/api/users/qa", headers=headers).status_code != 204:
                raise SystemExit("삭제 실패")
            recognize(probe, None)
            print(f"{engine.status()['model']} 20회 중앙값")
            for field in ("score", "gpu_ms", "elapsed_ms"):
                print(field, round(median(r[field] for r in replies), 4))
            print("정면·좌우 18장 등록, 축소 사진 일치, 다른 사람 불일치, 삭제 후 불일치 확인")
        finally:
            engine.close()


if __name__ == "__main__":
    main()
