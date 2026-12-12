# DataBranch Architecture

DataBranch is a GitOps-driven streaming Big Data platform on Kubernetes (Minikube) that versions both **pipeline code** (Git + Jenkins) and **data** (lakeFS + MinIO + automated quality gates).

## System Overview

```text
+--------------------+     GitHub Webhook      +-----------------------------------+
| GitHub Repository  | ----------------------> | Jenkins (host Docker + JCasC)     |
| main & feature br. |                         | - Unit tests (ruff + pytest)      |
+--------------------+                         | - Integration tests (Compose)     |
                                               | - Docker build & Hub push         |
+--------------------+     secrets/AppRole     | - Ansible deploy + Smoke test     |
| HashiCorp Vault    | <---------------------- | - ETL promote / preview gate      |
| (platform ns)      |                         +-----------------------------------+
+--------------------+                                    |               |
         |                                                v               v
         | Ansible lookup                     +----------------+  +------------------+
         +----------------------------------> | databranch ns  |  | databranch-      |
                                              | (production)   |  | preview ns (PRs) |
                                              +----------------+  +------------------+
```

## Planes & Components

### 1. Streaming & Data Plane (`platform` and `databranch` namespaces)
- **MinIO (`platform`)**: S3-compatible object store with buckets `dataset` (raw NYC TLC Parquet input under `yellow/`) and `lakefs-data` (lakeFS backing store).
- **Producer (`databranch`)**: Reads `yellow/*.parquet` row-group by row-group, normalizes columns/NaNs/ISO timestamps, and publishes JSON trip events to Kafka topic `trips` using a `TokenBucket` rate limiter (`RATE_PER_SEC`, hot-reloaded from ConfigMap mount `/config/rate`).
- **Apache Kafka (`platform`)**: KRaft single-broker cluster with 6 partitions on topic `trips`.
- **Ingest Worker (`databranch`)**: Consumes topic `trips` in consumer group `ingest`, buffers rows in memory (`RowBuffer` flushing on `FLUSH_ROWS=50000` or `FLUSH_SECONDS=30`), converts batches to canonical `TRIP_SCHEMA` Parquet (`pyarrow`), writes to lakeFS `main/raw/dt=<YYYY-MM-DD>/part-<uuid>.parquet`, and commits Kafka offsets synchronously (at-least-once).
- **KEDA Autoscaler (`keda` namespace)**: `ScaledObject` `ingest-worker-scaler` watches Kafka consumer lag (`lagThreshold: 5000`) and creates Kubernetes HPA `keda-hpa-ingest-worker-scaler` scaling `ingest-worker` between `1` and `5` replicas.
- **lakeFS (`platform`)**: Git-for-data repository `databranch` (`default_branch: main`) backed by MinIO and a persistent KV PVC. Provides copy-on-write data branches and atomic merges.
- **ETL Runner (`databranch` CronJob + one-off Jobs in `databranch` / `databranch-preview`)**:
  1. Commits pending raw objects on `main`.
  2. Creates an isolated lakeFS branch (`etl-run-*`, `etl-cron-*`, or `<feature-branch>`).
  3. Loads `raw/**/*.parquet` with DuckDB (`httpfs` extension pre-installed at build time).
  4. Applies deterministic cleaning (`clean.py`) counting rejects per reason, builds 3 curated tables (`hourly_trips`, `revenue_by_payment_type`, `trip_distance_bins`), and computes independent quality metrics (`quality.py`).
  5. Evaluates `gate/rules.yaml` via `gate/checks.py` (schema checks, reject/duplicate ratios, fare/distance bounds, time ordering, and `main` shrink threshold).
  6. Exits `2` and leaves the branch unmerged if any check fails; otherwise commits and merges atomically into `main` when `--merge-if-pass` is set.
- **Dashboard (`databranch`)**: 2-replica FastAPI app (`RollingUpdate` `maxUnavailable: 0`, `maxSurge: 1`) serving `/health`, `/ready` (lakeFS readiness), `/version` (`git_sha`, `image_tag`, `built_at`, `data_commit_id`), `/api/*` (DuckDB queries over `main/curated/` with 15s TTL cache), and Chart.js visualizations (vendored locally).

### 2. CI/CD & Configuration Plane
- **Ansible**: `site.yml` bootstraps namespaces, quotas, Vault, Kafka, MinIO/lakeFS, KEDA, and ELK. `deploy.yml` fetches runtime secrets from Vault via `community.hashi_vault` and rolls out workloads tagged by 7-char Git SHA.
- **`Jenkinsfile` (`databranch-main`)**: 8 stages — Checkout, Unit tests, Integration tests (`docker-compose.test.yml`), Build images, Push to Docker Hub (Vault AppRole), Deploy (`deploy.yml`), Smoke test, and Promote data (`run_etl_job.sh ... merge ... databranch`).
- **`Jenkinsfile.branch` (`databranch-branches`)**: Feature/PR flow running unit tests, building & pushing only the ETL image, running the ETL gate with `nomerge` in `databranch-preview`, archiving gate/diff JSON artifacts, and failing the build on gate failure.

### 3. Observability Plane (`platform` namespace)
- Every service writes single-line JSON logs to stdout (`common/logging_setup.py`).
- **Filebeat** DaemonSet tails pod logs in `databranch` and `databranch-preview` and ships them to **Logstash** (`5044`).
- Jenkins lifecycle events (`emit_event.sh`) POST directly to Logstash HTTP input (`30880`).
- **Logstash** parses JSON messages and indexes into **Elasticsearch** (`databranch-logs-YYYY.MM.DD`), surfaced in **Kibana** (`30561`).
