"""Random linear motion blur for YOLO training (#32).

Kiosk swipe frames are smeared by the hand's motion; training frames are mostly sharp, and albumentations
(Ultralytics' only blur, p=0.01) is not installed. install() appends MotionBlur to every training pipeline
Ultralytics builds afterwards; validation and the swipe gate never see it. Boxes are left as they are.
"""

import random

import cv2
import numpy as np

P = 0.5  # share of training images blurred
LENGTH = (5, 25)  # blur length in px, after resizing to imgsz 640


class MotionBlur:
    def __init__(self, p: float = P, length: tuple[int, int] = LENGTH):
        self.p, self.length = p, length

    def __call__(self, labels: dict) -> dict:
        if random.random() < self.p:
            n = random.randint(*self.length) | 1  # odd, so the line is centred
            k = np.zeros((n, n), np.float32)
            k[n // 2, :] = 1.0
            rot = cv2.getRotationMatrix2D((n / 2 - 0.5, n / 2 - 0.5), random.uniform(0, 180), 1.0)
            k = cv2.warpAffine(k, rot, (n, n))
            labels["img"] = cv2.filter2D(labels["img"], -1, k / k.sum())
        return labels


def install(p: float = P, length: tuple[int, int] = LENGTH) -> None:
    """Make ultralytics.data.dataset build its training transforms with MotionBlur last. Idempotent."""
    import ultralytics.data.dataset as ds

    if getattr(ds.v8_transforms, "motion_blur", False):
        return
    v8 = ds.v8_transforms

    def v8_transforms(dataset, imgsz, hyp, *args, **kwargs):
        t = v8(dataset, imgsz, hyp, *args, **kwargs)
        t.append(MotionBlur(p, length))
        return t

    v8_transforms.motion_blur = True
    ds.v8_transforms = v8_transforms
