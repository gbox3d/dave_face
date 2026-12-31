"""ONNX Runtime CUDA로 YuNet 얼굴 검출과 AuraFace-v1 인식을 실행한다."""

from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

MODEL = "yunet-2023mar+auraface-v1"
MODEL_DIR = Path(__file__).resolve().parents[3] / "models" / "onnx"
SIZE = 640
MIN_SCORE = 0.80
NMS_IOU = 0.30
STRIDES = (8, 16, 32)
HEADS = [f"{name}_{stride}" for name in ("cls", "obj", "bbox", "kps") for stride in STRIDES]


def yunet_input(bgr):
    """비율을 유지해 우측과 하단을 0으로 채운다. YuNet은 BGR 0~255를 사용한다."""
    h, w = bgr.shape[:2]
    scale = SIZE / max(w, h)
    resized = cv2.resize(bgr, (round(w * scale), round(h * scale)))
    canvas = np.zeros((SIZE, SIZE, 3), np.uint8)
    canvas[:resized.shape[0], :resized.shape[1]] = resized
    return cv2.dnn.blobFromImage(canvas), scale


def decode_yunet(heads, scale):
    """OpenCV FaceDetectorYN 방식으로 디코딩한 뒤 원본 좌표의 얼굴 5점만 반환한다."""
    boxes, scores, points = [], [], []
    for stride in STRIDES:
        cls = heads[f"cls_{stride}"].ravel().clip(0, 1)
        obj = heads[f"obj_{stride}"].ravel().clip(0, 1)
        confidence = np.sqrt(cls * obj)
        for idx in np.flatnonzero(confidence >= MIN_SCORE):
            row, col = divmod(int(idx), SIZE // stride)
            cell = np.array([col, row], dtype=np.float32)
            box = heads[f"bbox_{stride}"][0, idx]
            center = (cell + box[:2]) * stride
            size = np.exp(box[2:]) * stride
            boxes.append(np.concatenate((center - size / 2, size)).astype(int).tolist())
            scores.append(float(confidence[idx]))
            offsets = heads[f"kps_{stride}"][0, idx].reshape(5, 2)
            points.append((cell + offsets) * stride / scale)
    if len(boxes) <= 1:
        return points
    return [points[i] for i in cv2.dnn.NMSBoxes(boxes, scores, MIN_SCORE, NMS_IOU)]


def _run(session, blob, outputs=None):
    inputs = {session.get_inputs()[0].name: blob}
    started = perf_counter()
    result = session.run(outputs, inputs)
    return result, (perf_counter() - started) * 1000


class FaceGPU:
    def __init__(self):
        import onnxruntime as ort

        ort.preload_dlls(directory="")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")

        def open_model(filename):
            session = ort.InferenceSession(MODEL_DIR / filename, options,
                                           providers=["CUDAExecutionProvider"], enable_fallback=False)
            if session.get_providers()[0] != "CUDAExecutionProvider":
                raise RuntimeError("CUDAExecutionProvider unavailable")
            return session

        self.detector = open_model("face_detection_yunet_2023mar.onnx")
        self.recognizer = open_model("glintr100.onnx")
        # 두 모델의 첫 CUDA 호출이 끝나야 서비스가 ready 상태로 바뀐다.
        self.detect(np.zeros((SIZE, SIZE, 3), np.uint8))
        self.embed(np.zeros((112, 112, 3), np.uint8))

    def detect(self, bgr):
        blob, scale = yunet_input(bgr)
        outputs, elapsed = _run(self.detector, blob, HEADS)
        return decode_yunet(dict(zip(HEADS, outputs, strict=True)), scale), elapsed

    def embed(self, rgb112):
        # align에서 RGB로 바꿨다. AuraFace의 첫 연산은 Conv이므로 정규화는 여기서 한다.
        blob = cv2.dnn.blobFromImage(rgb112, scalefactor=1 / 127.5, mean=(127.5,) * 3)
        (output,), elapsed = _run(self.recognizer, blob)
        vector = output.reshape(512)
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm <= 0:
            raise ValueError("invalid AuraFace embedding")
        return vector / norm, elapsed
