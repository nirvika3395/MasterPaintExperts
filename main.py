from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ml_models.loader import ModelRegistry
from routers import damage, jobs, recolour, segmentation, status

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        ModelRegistry.load()
    except Exception:
        logger.exception("ModelRegistry.load() failed; CV endpoints may be unavailable")
    yield


def _cors_origins() -> list[str]:
    raw = os.environ.get(
        "CORS_ALLOW_ORIGINS",
        "https://masterpaintexperts.com.au,https://www.masterpaintexperts.com.au,"
        "http://localhost:8000,http://127.0.0.1:8000",
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app = FastAPI(title="MasterPaint AI", version="1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(jobs.router, prefix="/api/jobs", tags=["jobs"])
app.include_router(segmentation.router, prefix="/api/segment", tags=["segmentation"])
app.include_router(recolour.router, prefix="/api/recolour", tags=["recolour"])
app.include_router(damage.router, prefix="/api/damage", tags=["damage"])
app.include_router(status.router, prefix="/api/status", tags=["status"])
