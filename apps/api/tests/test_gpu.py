"""실제 YuNet 2023mar 출력 형태를 합성해 GPU 없이 검출 좌표와 중복 제거를 확인한다."""

import unittest

import numpy as np

from dave_face.gpu import decode_yunet, yunet_input


def empty_heads():
    return {f"{name}_{stride}": np.zeros((1, (640 // stride) ** 2, channels), np.float32)
            for stride in (8, 16, 32)
            for name, channels in (("cls", 1), ("obj", 1), ("bbox", 4), ("kps", 10))}


def candidate(heads, stride, row, col, score, offsets):
    idx = row * (640 // stride) + col
    heads[f"cls_{stride}"][0, idx] = 1.0
    heads[f"obj_{stride}"][0, idx] = score ** 2
    heads[f"bbox_{stride}"][0, idx] = (0, 0, np.log(64 / stride), np.log(80 / stride))
    heads[f"kps_{stride}"][0, idx] = offsets


class YuNetTests(unittest.TestCase):
    def test_input_preserves_bgr_and_aspect_ratio(self):
        for h, w in ((720, 1280), (1280, 720)):
            with self.subTest(size=(w, h)):
                frame = np.full((h, w, 3), (5, 100, 240), np.uint8)
                blob, scale = yunet_input(frame)
                self.assertEqual(blob.shape, (1, 3, 640, 640))
                self.assertEqual(blob.dtype, np.float32)
                self.assertEqual(scale, 0.5)
                np.testing.assert_array_equal(blob[0, :, h // 2 - 1, w // 2 - 1], [5, 100, 240])
                self.assertFalse(blob[0, :, -1, -1].any())

    def test_duplicate_box_uses_strongest_landmarks_at_original_scale(self):
        heads = empty_heads()
        candidate(heads, 8, 10, 20, 0.85, np.zeros(10))
        candidate(heads, 16, 5, 10, 0.98, [-1, -1, 1, -1, 0, 0, -1, 1, 1, 1])
        (points,) = decode_yunet(heads, scale=0.5)
        np.testing.assert_allclose(points, [[288, 128], [352, 128], [320, 160], [288, 192], [352, 192]])

    def test_separate_faces_survive_and_low_confidence_is_ignored(self):
        heads = empty_heads()
        candidate(heads, 32, 12, 16, 0.65, np.zeros(10))
        self.assertEqual(decode_yunet(heads, scale=1), [])
        candidate(heads, 8, 10, 10, 0.83, np.zeros(10))
        candidate(heads, 32, 5, 10, 0.95, np.zeros(10))
        self.assertEqual(len(decode_yunet(heads, scale=1)), 2)


if __name__ == "__main__":
    unittest.main()
