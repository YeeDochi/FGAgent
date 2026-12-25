"""Crops of real screenshots of the game (`harness/assets/samples`).

They stay on the PC where they were made and are not in git, so a test that needs one is skipped everywhere else.
"""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from harness.vision import ASSETS

SAMPLES = ASSETS / "samples"
HERE = any(SAMPLES.glob("*.png"))
needs_samples = pytest.mark.skipif(not HERE, reason="the crops of real screenshots are not on this PC")


def sample_picture(name: str, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    if not HERE:
        pytest.skip("the crops of real screenshots are not on this PC")
    return cv2.imdecode(np.fromfile(SAMPLES / name, np.uint8), flags)
