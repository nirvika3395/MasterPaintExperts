FROM python:3.11-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        git \
        libglib2.0-0 \
        libsm6 \
        libxext6 \
        libxrender1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install --no-cache-dir \
    torch==2.2.2+cpu \
    torchvision==0.17.2+cpu \
    --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY . /app

RUN mkdir -p /app/ml_models/weights \
    && curl -fsSL -o /app/ml_models/weights/sam_vit_b.pth \
        https://dl.fbaipublicfiles.com/segment_anything/sam_vit_b_01ec64.pth \
    && curl -fsSL -o /app/ml_models/weights/yolov8m.pt \
        https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8m.pt

ENV PYTHONUNBUFFERED=1
