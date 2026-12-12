# DataBranch

Streaming Big Data platform with GitOps-style data branching and automated quality gates.

## Overview

- **Producer**: Replays NYC TLC yellow taxi Parquet records into Apache Kafka (`trips` topic).
- **Ingest Worker**: Consumes from Kafka, buffers rows, and flushes partitioned Parquet files to lakeFS (`main`) via its S3 gateway. Autoscaled on Kafka lag via KEDA.
- **ETL**: Branches from `main` in lakeFS, cleans and curates tables (`hourly_trips`, `revenue_by_payment_type`, `trip_distance_bins`) with DuckDB, runs quality gate checks, and merges atomically into `main` only if the gate passes.
- **Dashboard**: FastAPI + Chart.js UI displaying curated metrics, running Git SHA, image tag, and current lakeFS `main` commit.
- **Delivery & Observability**: Jenkins CI/CD, Ansible + Kubernetes (Minikube), HashiCorp Vault, Filebeat -> Logstash -> Elasticsearch -> Kibana.

## Quickstart

```bash
# 1. Check host prerequisites
make check

# 2. Lint Python code
make lint

# 3. Run unit tests
make test
```

See [docs/HUMAN_STEPS.md](docs/HUMAN_STEPS.md) for manual setup steps (Docker Hub, Minikube, secrets, webhooks, dataset download, Kibana dashboard).
checking