FROM python:3.11-slim AS runtime-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YOLO_AUTOINSTALL=false \
    YOLO_CONFIG_DIR=/tmp/ultralytics \
    MPLCONFIGDIR=/tmp/matplotlib \
    HF_HOME=/home/user/.cache/huggingface \
    PORT=7860

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user
WORKDIR /app

COPY requirements.txt ./
RUN pip install --upgrade pip && \
    pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu && \
    pip install -r requirements.txt

# Pre-cache GroundingDINO weights used with local_files_only=True in group_localizer.py
RUN mkdir -p /home/user/.cache/huggingface && \
    python -c "from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor; m='IDEA-Research/grounding-dino-tiny'; r='a2bb814dd30d776dcf7e30523b00659f4f141c71'; AutoProcessor.from_pretrained(m, revision=r); AutoModelForZeroShotObjectDetection.from_pretrained(m, revision=r, use_safetensors=True)"

FROM runtime-base AS group-models
COPY scripts/export_group_species_verifier.py scripts/group_species_verifier.py ./scripts/
RUN pip install open_clip_torch==3.2.0 && \
    HF_HOME=/tmp/bioclip OMP_NUM_THREADS=2 python scripts/export_group_species_verifier.py /group-models/bioclip/group_species_verifier.pt
ADD --checksum=sha256:6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f \
    https://github.com/ultralytics/assets/releases/download/v8.4.0/mobile_sam.pt /group-models/mobile_sam.pt

FROM runtime-base AS runtime
COPY --chown=user:user server.py yolov8n-cls.pt ./
COPY --chown=user:user scripts ./scripts
COPY --chown=user:user models ./models
COPY --chown=user:user segmentation ./segmentation
COPY --from=group-models --chown=user:user /group-models/ ./models/

RUN chown -R user:user /home/user /app
USER user

EXPOSE 7860

CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-7860}"]
