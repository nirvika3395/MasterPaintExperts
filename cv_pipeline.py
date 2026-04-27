from __future__ import annotations

import base64
import os
from typing import Any

import cv2
import httpx
import numpy as np
from classical_damage import detect_damage_hints
from mask_codec import decode_mask, encode_mask
from ml_models.loader import ModelRegistry


def download_bytes(url: str) -> bytes:
    if url.startswith("s3://"):
        import boto3
        from urllib.parse import urlparse

        parsed = urlparse(url)
        bucket = parsed.netloc
        key = parsed.path.lstrip("/")
        client = boto3.client(
            "s3",
            region_name=os.environ.get("AWS_S3_REGION_NAME", "ap-southeast-2"),
            endpoint_url=os.environ.get("AWS_S3_ENDPOINT_URL") or None,
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
        )
        return client.get_object(Bucket=bucket, Key=key)["Body"].read()
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content


def run_segmentation(img_bytes: bytes) -> dict[str, Any]:
    image = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unable to decode image bytes")
    image_rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    if not ModelRegistry.sam_available or ModelRegistry.sam is None:
        raise RuntimeError("SAM model is not loaded")
    from segment_anything import SamAutomaticMaskGenerator

    h, w = image_rgb.shape[:2]
    min_area = int(h * w * 0.06)
    generator = SamAutomaticMaskGenerator(
        ModelRegistry.sam,
        min_mask_region_area=min_area,
        pred_iou_thresh=0.88,
        stability_score_thresh=0.92,
    )
    masks = generator.generate(image_rgb)
    wall_masks = sorted(
        [
            m
            for m in masks
            if m["area"] > min_area and m["bbox"][3] > h * 0.3
        ],
        key=lambda x: x["area"],
        reverse=True,
    )[:5]
    return {
        "masks": [
            {
                "id": i,
                "area": int(m["area"]),
                "bbox": [int(x) for x in m["bbox"]],
                "segmentation": encode_mask(m["segmentation"]),
            }
            for i, m in enumerate(wall_masks)
        ]
    }


DAMAGE_CLASSES = {
    0: "crack",
    1: "peeling_paint",
    2: "water_stain",
    3: "mould",
    4: "efflorescence",
    5: "hole",
    6: "scratch",
}


def _map_damage_class_from_label(label: str) -> str | None:
    label_l = label.lower()
    synonyms = (
        ("crack", "crack"),
        ("peel", "peeling_paint"),
        ("water", "water_stain"),
        ("stain", "water_stain"),
        ("mould", "mould"),
        ("mold", "mould"),
        ("efflorescence", "efflorescence"),
        ("hole", "hole"),
        ("scratch", "scratch"),
    )
    for needle, mapped in synonyms:
        if needle in label_l:
            return mapped
    return None


def classify_severity(conf: float, bbox: list[float]) -> str:
    x1, y1, x2, y2 = bbox
    area = max(0.0, (x2 - x1) * (y2 - y1))
    if area > 60000 or conf > 0.85:
        return "severe"
    if area > 18000 or conf > 0.65:
        return "moderate"
    return "minor"


def build_summary(detections: list[dict[str, Any]]) -> dict[str, Any]:
    severe = [d for d in detections if d["severity"] == "severe"]
    moderate = [d for d in detections if d["severity"] == "moderate"]
    minor = len(detections) - len(severe) - len(moderate)
    return {
        "total": len(detections),
        "severe": len(severe),
        "moderate": len(moderate),
        "minor": minor,
        "requires_urgent_attention": len(severe) > 0,
    }


def run_damage_detection(img_bytes: bytes) -> dict[str, Any]:
    image = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unable to decode image bytes")
    results = ModelRegistry.yolo(image, conf=0.35, iou=0.45, verbose=False)
    detections: list[dict[str, Any]] = []
    annotated = image.copy()
    names = {int(k): str(v) for k, v in results[0].names.items()}
    nc = len(names)
    for box in results[0].boxes:
        cls_id = int(box.cls)
        conf = float(box.conf)
        bbox = [float(x) for x in box.xyxy[0].tolist()]
        if nc == 7:
            mapped = DAMAGE_CLASSES.get(cls_id)
        else:
            mapped = _map_damage_class_from_label(names.get(cls_id, ""))
        if not mapped:
            continue
        sev = classify_severity(conf, bbox)
        colour = {
            "minor": (0, 200, 0),
            "moderate": (0, 165, 255),
            "severe": (0, 0, 220),
        }[sev]
        x1, y1, x2, y2 = map(int, bbox)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), colour, 3)
        label = f"{mapped} {conf:.0%}"
        cv2.putText(
            annotated,
            label,
            (x1, max(0, y1 - 10)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            colour,
            2,
        )
        detections.append(
            {
                "class": mapped,
                "confidence": round(conf, 3),
                "bbox": bbox,
                "severity": sev,
                "source": "yolo",
            }
        )

    for hint in detect_damage_hints(image):
        detections.append(hint)

    _, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 88])
    annotated_b64 = base64.b64encode(buf).decode("ascii")
    return {
        "detections": detections,
        "annotated_b64": annotated_b64,
        "summary": build_summary(detections),
    }


def extract_dominant_colours(img_bytes: bytes, seg_result: dict[str, Any]) -> list[dict[str, Any]]:
    image = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return []
    h, w = image.shape[:2]
    masks = seg_result.get("masks") or []
    if masks:
        mask = decode_mask(masks[0]["segmentation"], (h, w))
    else:
        mask = np.ones((h, w), dtype=bool)
    pixels = image[mask]
    if pixels.size == 0:
        return []
    pixels = np.float32(pixels.reshape(-1, 3))
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 0.6)
    uniq = len(np.unique(pixels, axis=0))
    k = int(max(1, min(5, uniq)))
    _, labels, centers = cv2.kmeans(
        pixels,
        k,
        None,
        criteria,
        3,
        cv2.KMEANS_PP_CENTERS,
    )
    colours: list[dict[str, Any]] = []
    for centre in centers:
        b, g, r = (int(centre[0]), int(centre[1]), int(centre[2]))
        hx = f"#{r:02x}{g:02x}{b:02x}"
        colours.append({"hex": hx, "bgr": [float(b), float(g), float(r)]})
    return colours


def maybe_upload_annotated_jpeg(
    annotated_b64: str, image_id: int, user_id: int
) -> str:
    raw = base64.b64decode(annotated_b64.encode("ascii"))
    bucket = os.environ.get("AWS_STORAGE_BUCKET_NAME", "")
    if bucket and os.environ.get("AWS_ACCESS_KEY_ID"):
        import boto3
        from urllib.parse import urlparse

        key = f"processed/{user_id}/{image_id}_damage.jpg"
        client = boto3.client(
            "s3",
            region_name=os.environ.get("AWS_S3_REGION_NAME", "ap-southeast-2"),
            endpoint_url=os.environ.get("AWS_S3_ENDPOINT_URL") or None,
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
        )
        client.put_object(Bucket=bucket, Key=key, Body=raw, ContentType="image/jpeg")
        endpoint = os.environ.get("AWS_S3_PUBLIC_BASE_URL", "").rstrip("/")
        if endpoint:
            return f"{endpoint}/{key}"
        region = os.environ.get("AWS_S3_REGION_NAME", "ap-southeast-2")
        return f"https://{bucket}.s3.{region}.amazonaws.com/{key}"
    return ""
