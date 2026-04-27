from __future__ import annotations

import os
import time

import httpx
from celery import Celery
from celery.signals import worker_process_init
from celery.utils.log import get_task_logger

from cv_pipeline import (
    download_bytes,
    extract_dominant_colours,
    maybe_upload_annotated_jpeg,
    run_damage_detection,
    run_segmentation,
)
from ml_models.loader import ModelRegistry

logger = get_task_logger(__name__)


@worker_process_init.connect
def _load_models_on_worker(**_kwargs) -> None:
    try:
        ModelRegistry.load()
    except Exception:
        logger.exception("Failed to load ML models inside Celery worker process")

celery = Celery(
    "masterpaint",
    broker=os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0"),
    backend=os.environ.get("CELERY_RESULT_BACKEND", "redis://redis:6379/1"),
)


def save_cv_result(
    image_id: int,
    wall_masks: list,
    dominant_colours: list,
    damage_detections: dict,
    processing_ms: int,
    processed_url: str = "",
    project_status: str = "complete",
) -> None:
    base = os.environ["DJANGO_INTERNAL_BASE_URL"].rstrip("/")
    url = f"{base}/internal/cv-result/"
    payload = {
        "image_id": image_id,
        "wall_masks": wall_masks,
        "dominant_colours": dominant_colours,
        "damage_detections": damage_detections,
        "processing_ms": processing_ms,
        "project_status": project_status,
    }
    if processed_url:
        payload["processed_url"] = processed_url
    headers = {"X-Internal-Key": os.environ["INTERNAL_API_SECRET"]}
    with httpx.Client(timeout=120.0) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()


def mark_failed(image_id: int) -> None:
    base = os.environ.get("DJANGO_INTERNAL_BASE_URL", "http://django:8000").rstrip("/")
    url = f"{base}/internal/cv-result/"
    payload = {
        "image_id": image_id,
        "wall_masks": [],
        "dominant_colours": [],
        "damage_detections": {"detections": [], "summary": {}},
        "processing_ms": 0,
        "project_status": "failed",
    }
    headers = {"X-Internal-Key": os.environ.get("INTERNAL_API_SECRET", "")}
    try:
        with httpx.Client(timeout=60.0) as client:
            client.post(url, json=payload, headers=headers)
    except Exception:
        logger.warning("Unable to mark failure for image %s", image_id, exc_info=True)


@celery.task(bind=True, max_retries=3)
def process_image_full(self, image_id: int, user_id: int, s3_url: str):
    start = time.time()
    try:
        img_bytes = download_bytes(s3_url)
        seg_result = run_segmentation(img_bytes)
        dmg_result = run_damage_detection(img_bytes)
        colours = extract_dominant_colours(img_bytes, seg_result)
        processed_url = maybe_upload_annotated_jpeg(
            dmg_result["annotated_b64"], image_id, user_id
        )
        wall_payload = [
            {
                "id": m["id"],
                "area": m["area"],
                "bbox": m["bbox"],
                "segmentation": m["segmentation"],
            }
            for m in seg_result["masks"]
        ]
        damage_store = {
            "detections": dmg_result["detections"],
            "summary": dmg_result["summary"],
        }
        save_cv_result(
            image_id=image_id,
            wall_masks=wall_payload,
            dominant_colours=colours,
            damage_detections=damage_store,
            processing_ms=int((time.time() - start) * 1000),
            processed_url=processed_url,
            project_status="complete",
        )
    except Exception as exc:
        logger.exception("CV pipeline failed")
        mark_failed(image_id)
        raise self.retry(exc=exc, countdown=30) from exc
