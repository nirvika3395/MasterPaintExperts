from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RecolourRequest(BaseModel):
    image_url: str
    mask_b64: str
    hex_code: str = Field(min_length=7, max_length=7)
    image_id: int


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    result: Any | None = None
