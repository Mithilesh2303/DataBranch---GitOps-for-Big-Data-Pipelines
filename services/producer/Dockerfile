FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY services/producer/requirements.txt /app/producer/requirements.txt
RUN pip install --no-cache-dir -r /app/producer/requirements.txt

COPY services/common /app/common
COPY services/producer /app/producer

ARG GIT_SHA=dev
ARG IMAGE_TAG=dev
ARG BUILT_AT=dev
ENV GIT_SHA=${GIT_SHA} \
    IMAGE_TAG=${IMAGE_TAG} \
    BUILT_AT=${BUILT_AT}

RUN useradd --create-home --shell /bin/bash appuser
USER appuser

CMD ["python", "-m", "producer.src.producer"]
