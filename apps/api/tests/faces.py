"""실제 사진 없이 코사인 유사도를 검증할 수 있는 관측값."""

import numpy as np

from dave_face.pipeline import Obs


def unit(v):
    return (v / np.linalg.norm(v)).astype(np.float32)


def stranger(seed=42):
    return unit(np.random.default_rng(seed).normal(size=512))


def frontal(seed=0):
    return Obs(unit(stranger(1) + 0.2 * stranger(100 + seed)))
