FROM python:3.11-slim

ARG GIT_SHA=dev
ARG IMAGE_TAG=dev
ARG BUILT_AT=dev

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    GIT_SHA=${GIT_SHA} \
    IMAGE_TAG=${IMAGE_TAG} \
    BUILT_AT=${BUILT_AT}

WORKDIR /app

COPY services/etl/requirements.txt /app/etl/requirements.txt
RUN pip install --no-cache-dir -r /app/etl/requirements.txt

COPY services/common /app/common
COPY services/etl /app/etl

RUN useradd --create-home --shell /bin/bash appuser
USER appuser

CMD ["python", "-m", "etl.src.run_etl"]
