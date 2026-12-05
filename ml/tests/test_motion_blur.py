"""Unit tests for the training motion blur (ml/scripts/motion_blur.py, #32)."""

import numpy as np
from motion_blur import MotionBlur


def _dot():
    img = np.zeros((64, 64, 3), np.uint8)
    img[30:34, 30:34] = 255  # a blur in any direction smears this into a streak
    return img


def test_blur_smears_into_a_streak_and_keeps_brightness_and_labels():
    img = _dot()
    out = MotionBlur(p=1.0, length=(15, 15))({"img": img.copy(), "cls": "kept"})
    assert out["img"].shape == img.shape and out["img"].dtype == np.uint8
    assert out["cls"] == "kept"
    assert (out["img"] > 0).sum() > (img > 0).sum() * 2  # spread along the streak
    assert out["img"].max() < 255
    assert abs(int(out["img"].astype(int).sum()) - int(img.astype(int).sum())) < img.astype(int).sum() * 0.1  # normalised kernel


def test_p_zero_leaves_the_image_untouched():
    img = _dot()
    assert np.array_equal(MotionBlur(p=0.0)({"img": img.copy()})["img"], img)
