"""YuNet의 5점으로 한 사람의 얼굴을 정렬하고 AuraFace 특징 벡터와 자동 촬영 안내를 반환한다."""

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

SCAN_POSES = ("center", "up", "up_right", "right", "down_right", "down", "down_left", "left", "up_left")

# InsightFace arcface_dst: 112x112 템플릿의 5점. 순서 = 이미지 기준 왼눈, 오른눈, 코, 왼입꼬리, 오른입꼬리.
ARCFACE_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                        [41.5493, 92.3655], [70.7299, 92.2041]])


@dataclass(frozen=True)
class Obs:
    emb: np.ndarray  # (512,) L2 정규화
    gpu_ms: float = field(default=0.0, compare=False)
    guide: str = "ready"
    pose: str = "center"
    # 첫 정면 보정에만 사용하며 API 응답이나 DB에 포함하지 않는다.
    pose_offset: tuple[float, float] | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Reject:
    reason: str
    gpu_ms: float = field(default=0.0, compare=False)


def umeyama(src, dst):
    """최소제곱 유사변환(스케일·회전·이동, 반사 없음) src -> dst 의 2x3 행렬. skimage SimilarityTransform 과 같다."""
    src, dst = np.asarray(src, dtype=np.float64), np.asarray(dst, dtype=np.float64)
    src_mean, dst_mean = src.mean(axis=0), dst.mean(axis=0)
    src_c, dst_c = src - src_mean, dst - dst_mean
    cov = dst_c.T @ src_c / len(src)
    u, s, vt = np.linalg.svd(cov)
    d = np.array([1.0, -1.0 if np.linalg.det(cov) < 0 else 1.0])
    rotation = u @ np.diag(d) @ vt
    scale = (s * d).sum() / (src_c ** 2).sum(axis=1).mean()
    return np.hstack([scale * rotation, (dst_mean - scale * rotation @ src_mean)[:, None]])


def align(bgr, kps):
    """원본 해상도 BGR 프레임 + 5점 -> 정렬된 112x112 RGB uint8."""
    crop = cv2.warpAffine(bgr, umeyama(kps, ARCFACE_DST), (112, 112), borderValue=0)
    return cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)


def _pose_offset(kps) -> tuple[float, float] | None:
    """거울 화면 기준으로 코의 상대 위치를 구한다. 회전이 과하면 None."""
    line = kps[1] - kps[0]
    distance = np.linalg.norm(line)
    if line[0] <= 0 or abs(line[1]) > 0.44 * distance:
        return None
    # 눈을 잇는 선을 수평축으로 삼아 가벼운 기울기를 보정한다.
    horizontal = line / distance
    vertical = np.array([-horizontal[1], horizontal[0]])
    eyes = (kps[0] + kps[1]) / 2
    mouth = (kps[3] + kps[4]) / 2
    height = (mouth - eyes) @ vertical
    if height < 0.5 * distance:
        return None
    yaw = (kps[2] - (eyes + mouth) / 2) @ horizontal / distance
    pitch = (kps[2] - eyes) @ vertical / height
    if abs(yaw) > 0.45 or not 0.04 < pitch < 0.98:
        return None

    # YuNet의 정면 코 높이는 눈과 입 사이 약 56%로 둔다. 거울 화면에서 좌우는 반대다.
    return -float(yaw), float(pitch) - 0.56


def _direction(x, y):
    if math.hypot(x, y) < 1:
        return "center"
    # 위를 0°로 삼고 시계 방향으로 45°씩 나눈다.
    sector = math.floor(math.atan2(x, -y) / (math.pi / 4) + 0.5) % 8
    return SCAN_POSES[sector + 1]


def relative_pose(reference: Obs, sample: Obs) -> str:
    """첫 정면을 원점으로 삼아 작은 움직임도 8방향으로 구분한다."""
    if reference.pose_offset is None or sample.pose_offset is None:
        return sample.pose
    x0, y0 = reference.pose_offset
    x, y = sample.pose_offset
    return _direction((x - x0) / 0.07, (y - y0) / 0.065)


def capture_guide(shape, kps, rgb112, pose):
    """자동 촬영에만 적용할 초기 기준. 원본 좌표와 정렬 이미지는 보관하지 않는다."""
    h, w = shape[:2]
    distance = np.linalg.norm(kps[1] - kps[0])
    if distance < max(40, 0.10 * min(w, h)):
        return "move_closer"
    if distance > 0.32 * min(w, h):
        return "move_back"
    # 얼굴 중심이 움직여도 눈·코·입이 원형 미리보기 안에 남아 있으면 그대로 정렬한다.
    relative = kps / np.array([w, h]) - .5
    if np.max(np.linalg.norm(relative, axis=1)) > .48:
        return "center_face"
    if pose is None:
        return "face_forward"

    # 가장자리 배경과 정렬 패딩을 제외하고 눈·코·입 영역을 평가한다.
    gray = cv2.cvtColor(rgb112[28:96, 18:94], cv2.COLOR_RGB2GRAY)
    brightness = gray.mean()
    if brightness < 45:
        return "too_dark"
    if brightness > 225:
        return "too_bright"
    if cv2.Laplacian(gray, cv2.CV_32F).var() < 40:
        return "blurry"
    return "ready"


class FacePipeline:
    def __init__(self, gpu):
        self.gpu = gpu

    def analyze(self, bgr) -> Obs | Reject:
        faces, detection_ms = self.gpu.detect(bgr)
        if not faces:
            return Reject("no_face", detection_ms)
        if len(faces) > 1:
            return Reject("multiple_faces", detection_ms)
        crop = align(bgr, faces[0])
        offset = _pose_offset(faces[0])
        pose = _direction(offset[0] / 0.11, offset[1] / 0.12) if offset is not None else None
        guide = capture_guide(bgr.shape, faces[0], crop, pose)
        embedding, recognition_ms = self.gpu.embed(crop)
        return Obs(embedding, detection_ms + recognition_ms, guide, pose or "center", offset)
