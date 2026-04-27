"""
Classical CV heuristics used when the YOLO head is not a dedicated 7-class
damage model (for example the default COCO YOLOv8 weights).
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np


def _bbox_from_mask(mask: np.ndarray) -> list[float]:
    ys, xs = np.where(mask)
    if ys.size == 0:
        return [0.0, 0.0, 0.0, 0.0]
    y1, y2 = float(ys.min()), float(ys.max())
    x1, x2 = float(xs.min()), float(xs.max())
    return [x1, y1, x2, y2]


def _severity_from_box(bbox: list[float], conf: float) -> str:
    x1, y1, x2, y2 = bbox
    area = max(0.0, (x2 - x1) * (y2 - y1))
    if area > 60000 or conf > 0.85:
        return "severe"
    if area > 18000 or conf > 0.65:
        return "moderate"
    return "minor"


def detect_damage_hints(image_bgr: np.ndarray) -> list[dict[str, Any]]:
    """
    Produce conservative, geometry- and colour-based hints for common wall issues.
    """
    detections: list[dict[str, Any]] = []
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 45, 135)
    lines = cv2.HoughLinesP(
        edges, rho=1, theta=np.pi / 180, threshold=120, minLineLength=40, maxGap=12
    )
    if lines is not None and len(lines) > 18:
        x1, y1, x2, y2 = 0.0, 0.0, float(image_bgr.shape[1]), float(image_bgr.shape[0])
        conf = min(0.82, 0.35 + len(lines) / 400.0)
        detections.append(
            {
                "class": "crack",
                "confidence": round(conf, 3),
                "bbox": [x1, y1, x2, y2],
                "severity": _severity_from_box([x1, y1, x2, y2], conf),
                "source": "classical",
            }
        )

    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    lower_mould = np.array([35, 40, 20])
    upper_mould = np.array([95, 255, 200])
    mask_mould = cv2.inRange(hsv, lower_mould, upper_mould)
    mask_mould = cv2.morphologyEx(
        mask_mould, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8), iterations=1
    )
    mask_mould = cv2.morphologyEx(
        mask_mould, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8), iterations=1
    )
    cnts, _ = cv2.findContours(mask_mould, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts:
        area = float(cv2.contourArea(c))
        if area < 2500.0:
            continue
        x, y, w, h = cv2.boundingRect(c)
        bbox = [float(x), float(y), float(x + w), float(y + h)]
        conf = min(0.9, 0.4 + math.log1p(area) / 25.0)
        detections.append(
            {
                "class": "mould",
                "confidence": round(conf, 3),
                "bbox": bbox,
                "severity": _severity_from_box(bbox, conf),
                "source": "classical",
            }
        )

    lower_stain = np.array([5, 40, 40])
    upper_stain = np.array([35, 255, 255])
    mask_stain = cv2.inRange(hsv, lower_stain, upper_stain)
    mask_stain = cv2.morphologyEx(
        mask_stain, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8), iterations=1
    )
    cnts2, _ = cv2.findContours(mask_stain, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts2:
        area = float(cv2.contourArea(c))
        if area < 4200.0:
            continue
        x, y, w, h = cv2.boundingRect(c)
        bbox = [float(x), float(y), float(x + w), float(y + h)]
        conf = min(0.88, 0.42 + math.log1p(area) / 28.0)
        detections.append(
            {
                "class": "water_stain",
                "confidence": round(conf, 3),
                "bbox": bbox,
                "severity": _severity_from_box(bbox, conf),
                "source": "classical",
            }
        )

    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    eff = cv2.inRange(l, 200, 255)
    eff = cv2.morphologyEx(eff, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cnts3, _ = cv2.findContours(eff, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts3:
        area = float(cv2.contourArea(c))
        if area < 800.0:
            continue
        x, y, w, h = cv2.boundingRect(c)
        bbox = [float(x), float(y), float(x + w), float(y + h)]
        conf = min(0.78, 0.36 + math.log1p(area) / 30.0)
        detections.append(
            {
                "class": "efflorescence",
                "confidence": round(conf, 3),
                "bbox": bbox,
                "severity": _severity_from_box(bbox, conf),
                "source": "classical",
            }
        )

    return detections[:25]
