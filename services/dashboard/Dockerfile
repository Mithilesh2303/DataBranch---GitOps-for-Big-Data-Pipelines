FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY services/dashboard/requirements.txt /app/dashboard/requirements.txt
RUN pip install --no-cache-dir -r /app/dashboard/requirements.txt

COPY services/common /app/common
COPY services/dashboard /app/dashboard

RUN useradd --create-home --shell /bin/bash appuser
USER appuser

# Install DuckDB httpfs extension at build time for non-root appuser.
RUN python -c "import duckdb; con = duckdb.connect(); con.execute('INSTALL httpfs; LOAD httpfs;')"

ARG GIT_SHA=dev
ARG IMAGE_TAG=dev
ARG BUILT_AT=dev
ENV GIT_SHA=${GIT_SHA} \
    IMAGE_TAG=${IMAGE_TAG} \
    BUILT_AT=${BUILT_AT}

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')" || exit 1

CMD ["uvicorn", "dashboard.src.main:app", "--host", "0.0.0.0", "--port", "8080"]
