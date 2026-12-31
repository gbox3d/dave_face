import math
import unittest

import cv2
import numpy as np

from dave_face import pipeline
from dave_face.pipeline import ARCFACE_DST, FacePipeline, Obs, Reject


class FakeGPU:
    def __init__(self, faces):
        self.faces = faces
        self.crops = []

    def detect(self, bgr):
        return self.faces, 2.0

    def embed(self, rgb112):
        self.crops.append(rgb112)
        vector = np.ones(512, dtype=np.float32)
        return vector / np.linalg.norm(vector), 4.0


def noise_frame(seed=0):
    return np.random.default_rng(seed).integers(0, 256, (640, 640, 3), dtype=np.uint8)


class UmeyamaTest(unittest.TestCase):
    def test_recovers_known_similarity(self):
        angle = math.radians(10)
        rot = 2.0 * np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
        src = ARCFACE_DST
        dst = src @ rot.T + np.array([30, -12])
        m = pipeline.umeyama(src, dst)
        np.testing.assert_allclose(m[:, :2], rot, atol=1e-9)
        np.testing.assert_allclose(m[:, 2], (30, -12), atol=1e-9)

    def test_identity_warp_reproduces_image(self):
        frame = noise_frame()[:112, :112].copy()
        crop = pipeline.align(frame, ARCFACE_DST)
        rgb = frame[..., ::-1]
        self.assertLessEqual(int(np.abs(crop.astype(int) - rgb.astype(int)).max()), 1)


class PoseTest(unittest.TestCase):
    def setUp(self):
        self.frame = noise_frame()

    def observe(self, points):
        result = FacePipeline(FakeGPU([points])).analyze(self.frame)
        self.assertEqual(result.guide, "ready")
        return result

    @staticmethod
    def landmarks(dx, dy):
        # 눈 간격 100px. 눈에서 입까지 100px 중 정면 코 높이는 56px.
        return np.array([[270, 270], [370, 270], [320 + dx, 326 + dy],
                         [280, 370], [360, 370]], dtype=np.float32)

    def test_mirrored_directions_and_neutral_dead_zone(self):
        for dx, dy, expected in (
            (0, 0, "center"), (-4, 7, "center"), (0, -18, "up"), (-15, -18, "up_right"),
            (-15, 0, "right"), (-15, 18, "down_right"), (0, 18, "down"),
            (15, 18, "down_left"), (15, 0, "left"), (15, -18, "up_left")
        ):
            with self.subTest(dx=dx, dy=dy):
                self.assertEqual(self.observe(self.landmarks(dx, dy)).pose, expected)

    def test_each_round_uses_its_own_center_for_small_turns(self):
        for x, y in ((-3, 7), (3, -6)):
            reference = self.observe(self.landmarks(x, y))
            self.assertEqual(reference.pose, "center")
            for dx, dy, expected in (
                (0, 0, "center"), (-4, 3, "center"), (0, -7, "up"), (-6, -6, "up_right"),
                (-8, 0, "right"), (-6, 6, "down_right"), (0, 7, "down"),
                (6, 6, "down_left"), (8, 0, "left"), (6, -6, "up_left")
            ):
                with self.subTest(center=(x, y), dx=dx, dy=dy):
                    sample = self.observe(self.landmarks(x + dx, y + dy))
                    self.assertEqual(pipeline.relative_pose(reference, sample), expected)
            self.assertNotIn("pose_offset", repr(reference))

    def test_relative_pose_without_measurements_preserves_reported_direction(self):
        sample = Obs(np.zeros(512), pose="left")
        reference = self.observe(self.landmarks(0, 0))
        self.assertEqual(pipeline.relative_pose(reference, sample), "left")
        self.assertEqual(pipeline.relative_pose(sample, reference), "center")

    def test_roll_compensation_and_sector_boundary(self):
        # 정규화한 (2, 0.75)는 오른쪽, (2, 0.92)는 오른쪽 아래 구역.
        rotation = cv2.getRotationMatrix2D((320, 320), 15, 1.15)
        for dy, expected in ((9, "right"), (11, "down_right")):
            points = self.landmarks(-22, dy)
            tilted = points @ rotation[:, :2].T + rotation[:, 2]
            self.assertEqual(self.observe(tilted).pose, expected)


class GuideTest(unittest.TestCase):
    def setUp(self):
        self.frame = noise_frame()
        self.front = (ARCFACE_DST - (56, 72)) * 3 + 320

    def guide(self, points, frame=None):
        result = FacePipeline(FakeGPU([points])).analyze(self.frame if frame is None else frame)
        # 수동 등록과 기존 인식은 촬영 가이드에 관계없이 같은 형식의 결과를 받는다.
        self.assertIsInstance(result, Obs)
        self.assertEqual(result.emb.shape, (512,))
        return result.guide

    def test_normal_pose_and_mild_tilt_are_allowed(self):
        self.assertEqual(self.guide(self.front), "ready")
        rotation = cv2.getRotationMatrix2D((320, 320), 10, 1)
        tilted = self.front @ rotation[:, :2].T + rotation[:, 2]
        self.assertEqual(self.guide(tilted), "ready")

    def test_distance_and_position(self):
        self.assertEqual(self.guide((self.front - 320) * .5 + 320), "move_closer")
        self.assertEqual(self.guide((self.front - 320) * 2.2 + 320), "move_back")
        for offset in ((180, 0), (-180, 0), (0, -180), (0, 180)):
            self.assertEqual(self.guide(self.front + offset), "ready")
        for offset in ((260, 0), (0, -260), (180, 180)):
            self.assertEqual(self.guide(self.front + offset), "center_face")

    def test_normal_turn_is_ready_and_reports_a_pose(self):
        result = FacePipeline(FakeGPU([PoseTest.landmarks(-16, -18)])).analyze(self.frame)
        self.assertEqual((result.guide, result.pose), ("ready", "up_right"))

    def test_excessive_turn_tilt_and_pitch(self):
        for nose_shift in ((52, 0), (-52, 0), (0, 70), (0, -70)):
            points = self.front.copy()
            points[2] += nose_shift
            self.assertEqual(self.guide(points), "face_forward")
        rotation = cv2.getRotationMatrix2D((320, 320), 30, 1)
        self.assertEqual(self.guide(self.front @ rotation[:, :2].T + rotation[:, 2]), "face_forward")

    def test_lighting_and_focus_use_the_face_instead_of_the_background(self):
        for level, expected in ((25, "too_dark"), (245, "too_bright"), (128, "blurry")):
            with self.subTest(level=level):
                frame = self.frame.copy()
                frame[180:460, 180:460] = level
                self.assertEqual(self.guide(self.front, frame), expected)


class AnalyzeTest(unittest.TestCase):
    def test_embeds_one_aligned_face_and_reports_both_inferences(self):
        gpu = FakeGPU([ARCFACE_DST + (100, 200)])
        frame = noise_frame()
        result = FacePipeline(gpu).analyze(frame)
        self.assertIsInstance(result, Obs)
        self.assertEqual(result.gpu_ms, 6.0)
        self.assertAlmostEqual(float(np.linalg.norm(result.emb)), 1.0, places=5)
        np.testing.assert_array_equal(gpu.crops[0], frame[200:312, 100:212, ::-1])

    def test_rejected_frames_never_reach_recognition(self):
        for count, reason in ((0, "no_face"), (2, "multiple_faces")):
            with self.subTest(reason=reason):
                gpu = FakeGPU([ARCFACE_DST] * count)
                result = FacePipeline(gpu).analyze(noise_frame())
                self.assertEqual(result, Reject(reason))
                self.assertEqual(result.gpu_ms, 2.0)
                self.assertEqual(gpu.crops, [])


if __name__ == "__main__":
    unittest.main()
