# DataBranch: Agent Build Instructions

Audience: a coding agent (Google Antigravity or similar) working inside an empty Git repository called `databranch`. Read this whole file before writing any code. It defines every file to create, how each behaves, and how to verify it.

Course context: CSE 816 Software Production Engineering final project. Deployment and automation carry more weight than application features. Keep the application small and the delivery pipeline excellent.

---

## 0. How you must work

1. **One milestone per run.** The user will say which milestone to execute (M0 to M4, section 12). Do only that milestone, end in a working committed state, then stop and report: what you built, which verification commands you ran with their output, what is blocked, and which human steps remain (section 11).
2. **Verify, never assume.** Before pinning any Docker image tag, pip package, Helm chart, Ansible collection or Jenkins plugin, confirm it exists (for example `docker manifest inspect`, `pip index versions`, `helm search repo`, `ansible-galaxy collection list`). Pin exact versions in files. Record every non-obvious choice in `docs/decisions.md`. Never rely on memory for versions or on image names that may have changed distribution (MinIO and Bitnami are known to have changed).
3. **Run what you write.** Every milestone has verification commands in section 12. Run them and fix failures until they pass. Do not report a milestone as done on unverified work.
4. **No secrets in Git.** Use `.env.example` and `ansible/secrets.local.yml.example`. Real values live in gitignored files, Vault, or Jenkins credentials.
5. **Stay in scope.** Build only what this file lists. No Spark, no extra services, no UI frameworks beyond what is named.
6. **Code standards.** Python 3.11, type hints, `ruff` clean, small functions, docstrings on public functions, structured JSON logging (section 4.2), unit tests next to the code.
7. **Git.** Commit at the end of each milestone with message `M<n>: <summary>`. Do not push unless asked.
8. **If something needs a human** (accounts, tokens, UI clicks, webhooks), write it into `docs/HUMAN_STEPS.md`, continue with everything else, and list it in your report.
9. If a requirement is impossible or too heavy, use the fallback in section 13 and log it in `docs/decisions.md` instead of silently changing the design.

---

## 1. Project in brief

DataBranch is a streaming Big Data platform whose point is its delivery pipeline.

- A producer replays NYC TLC yellow taxi trips into Kafka.
- Autoscaling ingest workers write Parquet into a lakeFS repository on MinIO (branch `main` is production data).
- An ETL job cleans the data and builds three small curated tables, but always on a **data branch**: it branches from `main`, transforms, runs a quality **gate**, and merges to `main` only if the gate passes.
- A small FastAPI dashboard shows the curated tables and the running version.
- Jenkins automates everything: a GitHub push builds, tests, pushes images to Docker Hub, deploys to Kubernetes with Ansible, smoke tests, and promotes data. Feature branches get their own data branch and gate run.
- Logs from everything flow through Filebeat, Logstash and Elasticsearch to Kibana.
- Vault holds credentials. KEDA (which creates a Kubernetes HPA) scales ingestion on Kafka lag.

Mandatory flow (must work on `main` first): push to GitHub, Jenkins builds and tests, images go to Docker Hub, deploy to Kubernetes, the change is visible on refresh, logs appear in Kibana.

---

## 2. Fixed decisions

| Area | Decision |
|---|---|
| Language | Python 3.11 |
| Cluster | Minikube (docker driver), namespaces `platform`, `databranch`, `databranch-preview` |
| Registry | Docker Hub, public repositories named `<DOCKERHUB_USER>/databranch-<service>` (public avoids image pull secrets) |
| Image tag | Short Git SHA (7 chars). Also tag `latest` for convenience, but deploy by SHA only |
| Streaming | Apache Kafka, official `apache/kafka` image, KRaft, single broker, topic `trips` with 6 partitions |
| Object store | MinIO (S3 API) with buckets `dataset` and `lakefs-data` |
| Data versioning | lakeFS (local KV store on a PVC, dev mode), repository `databranch`, default branch `main` |
| Processing | DuckDB over Parquet via lakeFS S3 gateway |
| App | FastAPI plus one HTML page with Chart.js (vendored locally, no CDN at runtime) |
| Logging | Filebeat DaemonSet to Logstash to Elasticsearch to Kibana, single node, security disabled, 1 GB heap |
| Secrets | HashiCorp Vault in dev mode (in cluster), KV v2 at `secret/databranch/` |
| Autoscaling | KEDA Kafka scaler, min 1, max 5 replicas |
| CI/CD | Jenkins in a host container, configured with JCasC and Job DSL |
| Config mgmt | Ansible with `kubernetes.core` and `community.hashi_vault` collections |
| Dataset | NYC TLC yellow taxi Parquet, 24 to 36 consecutive recent months (about 3 to 5 GB) |

---

## 3. Repository layout (create exactly this)

```
databranch/
  DATABRANCH_AGENT_SPEC.md        # this file
  README.md  Makefile  ruff.toml
  .gitignore  .dockerignore  .env.example
  Jenkinsfile                     # main pipeline
  Jenkinsfile.branch              # multibranch pipeline (feature branches and PRs)
  docker-compose.yml              # local dev stack
  docker-compose.test.yml         # integration test stack
  services/
    common/
      __init__.py  logging_setup.py  config.py  schema.py
      storage.py  lakefs_utils.py
    producer/
      Dockerfile  requirements.txt  src/producer.py  tests/
    ingest_worker/
      Dockerfile  requirements.txt  src/worker.py  src/buffer.py  tests/
    etl/
      Dockerfile  requirements.txt
      src/run_etl.py
      src/transforms/{__init__,clean,curate,quality}.py
      src/gate/{__init__,checks}.py  src/gate/rules.yaml
      tests/
    dashboard/
      Dockerfile  requirements.txt
      src/main.py  src/data.py
      src/templates/index.html  src/static/app.js  src/static/chart.umd.min.js
      tests/
  tests/integration/{conftest.py,test_pipeline.py,test_gate_failure.py}
  ansible/
    ansible.cfg  requirements.yml  site.yml  deploy.yml  teardown.yml
    inventory/hosts.yml  group_vars/all.yml  secrets.local.yml.example
    roles/{prereqs,vault,kafka,minio_lakefs,keda,elk,app}/{tasks,templates,defaults}/
  jenkins/
    Dockerfile  plugins.txt  casc.yaml  docker-compose.jenkins.yml
  observability/
    filebeat.yml  logstash.conf  kibana/README.md  (dashboards.ndjson added by a human)
  scripts/
    check_prereqs.sh  download_data.sh  upload_dataset.sh  loadtest.sh
    emit_event.sh  smoke_test.sh  run_etl_job.sh  etl-job.yaml.tmpl
    jenkins_kubeconfig.sh  import_kibana.sh  cleanup_branches.sh
    demo_bad_commit.sh  demo_bad_data.sh
  docs/
    architecture.md  decisions.md  HUMAN_STEPS.md  demo-script.md
```

Build context for every service image is the **repository root** so each Dockerfile can `COPY services/common /app/common`. Dockerfiles use `-f services/<name>/Dockerfile`.

---

## 4. Shared conventions

### 4.1 Environment variables (read through `common/config.py`)

| Variable | Purpose | Default |
|---|---|---|
| `KAFKA_BOOTSTRAP` | Kafka address | `kafka:9092` |
| `KAFKA_TOPIC` | topic | `trips` |
| `KAFKA_GROUP` | consumer group | `ingest` |
| `S3_ENDPOINT` | MinIO endpoint | `http://minio:9000` |
| `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` | MinIO credentials | none |
| `DATASET_BUCKET` | raw TLC files bucket | `dataset` |
| `LAKEFS_ENDPOINT` | lakeFS API and S3 gateway | `http://lakefs:8000` |
| `LAKEFS_ACCESS_KEY` / `LAKEFS_SECRET_KEY` | lakeFS credentials | none |
| `LAKEFS_REPO` | repository | `databranch` |
| `RATE_PER_SEC` | producer rate | `200` |
| `FLUSH_SECONDS` / `FLUSH_ROWS` | worker flush thresholds | `30` / `50000` |
| `GIT_SHA` / `IMAGE_TAG` / `BUILT_AT` | build metadata, baked in as build args | `dev` |
| `GATE_RULES_PATH` | gate rules file | `/app/etl/gate/rules.yaml` |

### 4.2 Structured logging (`common/logging_setup.py`)

Every service logs one JSON object per line to stdout:

```json
{"timestamp":"2026-01-01T10:00:00.123Z","service":"ingest_worker","level":"INFO","event":"batch_flushed","rows":50000,"lag":{"0":120,"1":98}}
```

Required fields: `timestamp` (UTC ISO 8601), `service`, `level`, `event`. Add event-specific fields as top-level keys. Also include `pod` (from `HOSTNAME`). Provide `get_logger(service)` and `log_event(logger, event, **fields)`. Never print plain text.

Required events: `producer_progress`, `worker_started`, `batch_flushed` (rows, lag per partition), `etl_started`, `branch_created`, `etl_finished` (duration_s), `gate_result` (passed, failed_rules), `branch_merged`, `request` (dashboard, method, path, status, duration_ms), `app_started` (git_sha, image_tag).

### 4.3 Shared modules

- `schema.py`: canonical `pyarrow` schema for trips. **Inspect the real TLC files first.** Column names and types differ across years (for example `Airport_fee` versus `airport_fee`, `passenger_count` as float). Lowercase all names, define required columns (pickup and dropoff timestamps, `passenger_count`, `trip_distance`, `pulocationid`, `dolocationid`, `payment_type`, `fare_amount`, `total_amount`) and coerce everything else leniently. Use only months that share a schema or normalise in the producer.
- `storage.py`: boto3 client factories for MinIO and for the lakeFS S3 gateway (path-style addressing), plus helpers `put_parquet(table, bucket, key)` and `list_keys(prefix)`.
- `lakefs_utils.py`: wrapper over the official `lakefs` Python SDK (verify the package and API). Functions: `ensure_repo()`, `commit(branch, message)`, `create_branch(name, source="main")`, `merge(branch, into="main")`, `delete_branch(name)`, `head_commit_id(ref)`, `list_branches()`. Merge conflicts raise a typed error.

---

## 5. Services

### 5.1 producer (`services/producer/src/producer.py`)

- Lists `.parquet` objects under `yellow/` in the `dataset` bucket, reads them with pyarrow row group by row group, converts rows to JSON (timestamps as ISO strings, NaN as null).
- Publishes with `confluent-kafka` to `KAFKA_TOPIC` using a token-bucket limiter set by `RATE_PER_SEC`. Rate can be changed at runtime by re-reading a ConfigMap-mounted file `/config/rate` every 5 seconds if present (this is how `loadtest.sh` raises load without a restart).
- Loops over the dataset forever when `LOOP=true`.
- Logs `producer_progress` every 10 seconds (rows sent, current rate).

### 5.2 ingest_worker (`src/worker.py`, `src/buffer.py`)

- `confluent-kafka` consumer in group `KAFKA_GROUP`, manual offset commits (at-least-once).
- `buffer.py`: in-memory row buffer with `add(row)` and `should_flush()` (rows or seconds threshold). Unit tested.
- Flush: build a pyarrow table using `schema.py`, write one Parquet file to lakeFS `main` at `raw/dt=<UTC ingestion date>/part-<uuid>.parquet` through the S3 gateway, then commit Kafka offsets. Log `batch_flushed` with rows and per-partition lag (high watermark minus current position).
- Flush and exit cleanly on SIGTERM so scaling down loses nothing.
- Do not commit lakeFS on every flush. The ETL commits pending raw objects (section 5.3).

### 5.3 etl (`services/etl/src/run_etl.py`)

CLI: `python -m run_etl --branch NAME [--merge-if-pass] [--rules PATH] [--report-path PATH]`

Exit codes: `0` success, `2` gate failed, `1` error.

Steps:
1. Commit pending raw objects on `main` ("ingest snapshot"), because child branches only see committed data.
2. Create branch `NAME` from `main`. Log `branch_created`.
3. DuckDB reads `s3://<repo>/<branch>/raw/**/*.parquet` through the lakeFS S3 gateway (`s3_endpoint`, `s3_url_style='path'`, `s3_use_ssl=false`). Install and load the `httpfs` extension **at Docker build time**, not at runtime.
4. `transforms/clean.py`: apply cleaning rules and count rejects per reason. Rules: pickup before dropoff, `fare_amount >= 0`, `0 < trip_distance <= 200`, passenger count not null, timestamps within a sane range (not outside the file period by years). Rejected rows are counted, not stored.
5. `transforms/curate.py`: write each table as one Parquet file at `curated/<table>/data.parquet` on the branch:
   - `hourly_trips`: pickup hour, trips, average fare, average distance
   - `revenue_by_payment_type`: payment type, trips, total revenue
   - `trip_distance_bins`: bin label, trips
6. `transforms/quality.py`: compute metrics from the **cleaned** relation (independent of the cleaning code): `rows_raw`, `rows_clean`, `rejected_by_reason`, `min_fare`, `max_distance`, `bad_time_order_count`, `duplicate_count`. Write them to `curated/_quality/metrics.json`.
7. Run the gate (section 5.3.1). Write the JSON report to `--report-path` and print it as a single final log line with `event: gate_result`.
8. Commit on the branch. If the gate passed and `--merge-if-pass` is set, merge into `main` (atomic), log `branch_merged`. On a merge conflict, retry once from step 2. If the gate failed, leave the branch and exit `2`.

#### 5.3.1 Gate (`src/gate/checks.py`, `rules.yaml`)

Each check returns `{name, passed, value, threshold}`. Rules apply to the curated output and metrics, not to raw rows (real TLC data legitimately contains dirty rows):

```yaml
required_curated_tables: [hourly_trips, revenue_by_payment_type, trip_distance_bins]
max_rejected_ratio: 0.05
max_duplicate_ratio: 0.01
min_fare_amount: 0
max_trip_distance: 200
max_bad_time_order_count: 0
max_table_shrink_ratio: 0.20   # versus curated tables on main, skipped if main has none
```

Also check each curated table's schema. The overall gate passes only if every check passes. Unit test each check with pass and fail fixtures.

Design intent: removing the fare filter from `clean.py` makes `min_fare` negative and fails the gate (`demo_bad_commit.sh`); injecting many bad rows pushes `max_rejected_ratio` over the threshold (`demo_bad_data.sh`).

### 5.4 dashboard (`services/dashboard/src`)

FastAPI app with JSON request logging middleware.

- `GET /health`: 200 when the process is up.
- `GET /ready`: 200 when it can read from lakeFS, otherwise 503. In milestone M1, return 200 with sample data (no lakeFS yet).
- `GET /version`: `{git_sha, image_tag, built_at, data_commit_id}`. `data_commit_id` is the current `main` commit from lakeFS (`"n/a"` before M3).
- `GET /api/hourly_trips`, `/api/revenue_by_payment_type`, `/api/trip_distance_bins`: read `curated/<table>/data.parquet` from ref `main` through DuckDB with a 15 second cache.
- `GET /`: HTML page with three Chart.js charts (vendored, no CDN) and a footer showing git SHA, image tag and data commit id. The page title and a visible header string come from one constant so a one-line change is a visible demo change.

---

## 6. Docker and Compose

- One Dockerfile per service: `python:3.11-slim`, non-root user, `PYTHONUNBUFFERED=1`, build args `GIT_SHA`, `IMAGE_TAG`, `BUILT_AT` stored as env, `HEALTHCHECK` where useful. The ETL image installs DuckDB `httpfs` at build time.
- `docker-compose.yml` (dev): `kafka`, `minio`, `minio-init` (creates buckets using the MinIO client image, verify availability), `lakefs`, `dashboard`, and profiles `streaming` for `producer` and `ingest_worker`. Expose dashboard on `8080`, MinIO console on `9001`, lakeFS on `8000`.
- `docker-compose.test.yml`: `kafka`, `minio`, `minio-init`, `lakefs` only, with healthchecks so `docker compose up -d --wait` blocks until ready. Tests run from the host against mapped ports.

Reference settings (verify against current official docs before use):

- Kafka KRaft single node: `KAFKA_NODE_ID=1`, `KAFKA_PROCESS_ROLES=broker,controller`, `KAFKA_LISTENERS=PLAINTEXT://:9092,CONTROLLER://:9093`, `KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://kafka:9092`, `KAFKA_CONTROLLER_LISTENER_NAMES=CONTROLLER`, `KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT`, `KAFKA_CONTROLLER_QUORUM_VOTERS=1@localhost:9093`, replication factors and min ISR set to 1.
- lakeFS: `LAKEFS_DATABASE_TYPE=local`, `LAKEFS_BLOCKSTORE_TYPE=s3`, S3 endpoint set to MinIO with force-path-style, bucket region discovery off, an `AUTH_ENCRYPT_SECRET_KEY`, and installation user and keys supplied through environment variables so setup is non-interactive.

---

## 7. Ansible

Everything deploys through Ansible. Do not replace it with ad hoc kubectl or Helm scripts. Use `kubernetes.core.k8s` with Jinja2 templates, and `kubernetes.core.helm` only where a trusted chart exists and its images are verified available. Roles must be idempotent, driven by `group_vars/all.yml`, and pass `ansible-lint`. Target is `localhost` using the Minikube kubeconfig.

| Role | Tasks |
|---|---|
| `prereqs` | create the three namespaces, ResourceQuota and LimitRange, verify a default StorageClass exists |
| `vault` | Vault in dev mode (StatefulSet or Deployment), Service as NodePort, enable KV v2, write per-consumer policies, enable AppRole for Jenkins, **seed secrets from `ansible/secrets.local.yml`** (dev mode is in-memory, so re-run `site.yml` after a Vault restart) |
| `kafka` | StatefulSet with PVC, headless Service, a Job that creates topic `trips` with 6 partitions |
| `minio_lakefs` | MinIO StatefulSet and PVC, bucket-init Job, lakeFS Deployment with PVC for local KV, Secrets, repository-init Job |
| `keda` | install KEDA (Helm), wait until CRDs are ready |
| `elk` | Elasticsearch, Logstash, Kibana, Filebeat DaemonSet (configs from `observability/`), then run `scripts/import_kibana.sh` if `dashboards.ndjson` exists |
| `app` | read secrets with the `community.hashi_vault.hashi_vault` lookup and create Kubernetes Secrets, then deploy producer, ingest_worker plus ScaledObject, dashboard Deployment and Service, ETL CronJob |

Playbooks:
- `site.yml`: prereqs, vault, kafka, minio_lakefs, keda, elk (platform bootstrap, everything except `app`).
- `deploy.yml`: role `app` only; requires `-e image_tag=<sha> -e dockerhub_user=<user>`; fails fast if either is missing.
- `teardown.yml`: removes namespaces and PVCs.

`group_vars/all.yml` holds namespaces, pinned image versions, resource requests and limits, ScaledObject parameters, and the Vault URL (Minikube IP plus NodePort).

---

## 8. Kubernetes objects (templates under `roles/app/templates` and platform roles)

- Every workload has resource requests and limits.
- **dashboard**: Deployment, 2 replicas, `RollingUpdate` with `maxUnavailable: 0` and `maxSurge: 1`, readiness on `/ready`, liveness on `/health`, Service of type NodePort. This is the zero-downtime release.
- **ingest_worker**: Deployment plus KEDA `ScaledObject` with the Kafka trigger (bootstrap servers, consumer group `ingest`, topic `trips`, `lagThreshold` about 5000), `minReplicaCount: 1`, `maxReplicaCount: 5` (never above the partition count), reasonable polling and cooldown intervals. KEDA creates an HPA, so `kubectl get hpa` must show it.
- **producer**: Deployment with a ConfigMap mounted at `/config/rate` for runtime rate changes.
- **ETL**: CronJob every 10 minutes in `databranch`, `concurrencyPolicy: Forbid`, running `run_etl --branch etl-run-<timestamp> --merge-if-pass`, `backoffLimit: 0`. Branch ETL runs from Jenkins are one-off Jobs in `databranch-preview` created from `scripts/etl-job.yaml.tmpl`.
- PVCs for Kafka, MinIO, Elasticsearch and lakeFS.

---

## 9. Jenkins

### 9.1 Container (`jenkins/`)

- `Dockerfile` based on the official Jenkins LTS (JDK 17) image, adding: Docker CLI plus Compose plugin, `kubectl`, `helm`, `ansible` (with the required collections from `ansible/requirements.yml`), Python 3.11 with pip, `ruff`, `pytest`, `gettext` (for `envsubst`), `curl`, `jq`.
- `docker-compose.jenkins.yml`: mounts `/var/run/docker.sock`, a named volume for `JENKINS_HOME`, the repo-local `jenkins/kubeconfig` (read only), and joins the external Docker network `minikube` so it can reach the cluster.
- `scripts/jenkins_kubeconfig.sh` creates a self-contained kubeconfig (`kubectl config view --raw --flatten --minify`) whose server points at the Minikube container address reachable from the `minikube` Docker network. This is a known pain point; document the result in `docs/decisions.md`.
- `plugins.txt`: pipeline, git, github, github-branch-source, docker-workflow, hashicorp-vault-plugin, credentials-binding, configuration-as-code, job-dsl, timestamper. Verify names and pin versions.
- `casc.yaml`: admin user from environment variables, global env (`DOCKERHUB_USER`, `LOGSTASH_URL`, `VAULT_ADDR`), Vault plugin configuration with AppRole, and Job DSL that creates:
  1. `databranch-main`: pipeline from SCM using `Jenkinsfile`, branch `main`, trigger `githubPush()` (this is the **GitHub hook trigger for GITScm polling** option, enable it explicitly).
  2. `databranch-branches`: multibranch pipeline with a GitHub branch source, script path `Jenkinsfile.branch`, webhook driven.

### 9.2 Main pipeline (`Jenkinsfile`)

Options: timestamps, disable concurrent builds. `IMAGE_TAG` is the first 7 chars of the Git commit.

Stages, in order:
1. **Checkout**, then `scripts/emit_event.sh pipeline_started running`.
2. **Unit tests**: create a venv, install each service's requirements, `ruff check`, `pytest services`.
3. **Integration tests**: `docker compose -f docker-compose.test.yml up -d --wait`, `pytest tests/integration`, `down -v` in a `finally` or post-always block.
4. **Build images** for producer, ingest_worker, etl and dashboard with `--build-arg GIT_SHA --build-arg IMAGE_TAG --build-arg BUILT_AT`.
5. **Push** to Docker Hub with credentials from Vault via the Vault plugin (`withVault`). Fall back to Jenkins credentials binding and record this in `docs/decisions.md`.
6. **Deploy**: `ansible-playbook ansible/deploy.yml -e image_tag=$IMAGE_TAG -e dockerhub_user=$DOCKERHUB_USER`. Then `scripts/emit_event.sh deploy_done success`.
7. **Smoke test**: `scripts/smoke_test.sh $IMAGE_TAG` waits for rollout, then asserts `/health` is 200 and `/version` reports the same `git_sha`.
8. **Promote data**: `scripts/run_etl_job.sh etl-run-$BUILD_NUMBER merge $IMAGE_TAG databranch`. Archive the gate report.

Post always: `emit_event.sh pipeline_finished <result>` and `archiveArtifacts` for reports.

### 9.3 Branch pipeline (`Jenkinsfile.branch`)

For feature branches and PRs: unit tests, build and push **only the ETL image** tagged with the branch SHA, then `scripts/run_etl_job.sh <sanitised-branch> nomerge <tag> databranch-preview`, archive the gate report and a data diff summary versus `main`, and fail the build if the gate fails. Emit `gate_result` events.

### 9.4 Scripts

- `emit_event.sh <event> <status> [key=value ...]`: POSTs JSON (job, branch, build number, sha, status, event, duration) to `$LOGSTASH_URL` (Logstash HTTP input). Never fails the build if Logstash is down.
- `run_etl_job.sh <branch> <merge|nomerge> <image_tag> <namespace>`: renders `etl-job.yaml.tmpl` with `envsubst`, applies it, waits for completion or failure with `kubectl wait`, prints the pod logs, extracts the final `gate_result` line into a report file, and returns the Job's result (non-zero when the gate failed).
- `smoke_test.sh <tag>`: waits for rollout, polls with retries, prints a clear failure message.

---

## 10. Observability

- `filebeat.yml`: Kubernetes autodiscover for namespaces `databranch` and `databranch-preview`, `add_kubernetes_metadata`, output to Logstash on 5044.
- `logstash.conf`: inputs `beats` (5044) and `http` (8080, for Jenkins events). Filter: if `message` starts with `{`, parse it as JSON into top-level fields; parse `timestamp` with the date filter; tag Jenkins events with `source: jenkins`. Output: Elasticsearch index `databranch-logs-%{+YYYY.MM.dd}`.
- Elasticsearch single node, security off, 1 GB heap. Kibana points at it.
- `scripts/import_kibana.sh`: create the data view `databranch-logs-*` through the Kibana API (header `kbn-xsrf: true`), then import `observability/kibana/dashboards.ndjson` with overwrite when present.
- The dashboard itself is a **human step** (section 11). Document in `observability/kibana/README.md` the panels to build: ingest throughput, consumer lag and worker count, ETL runs and durations, gate pass versus fail, pipeline builds by status, branch creations and merges, errors by service.

---

## 11. Human steps (write these into `docs/HUMAN_STEPS.md`; you cannot do them)

1. Create a GitHub repository, push the code, create a Docker Hub account and an access token.
2. Start Minikube with enough resources (about 6 CPUs and 10 to 12 GB RAM, docker driver) and enable the storage provisioner.
3. Copy `ansible/secrets.local.yml.example` to `ansible/secrets.local.yml` and fill in the values (Docker Hub token, MinIO and lakeFS keys).
4. Expose Jenkins with ngrok or smee.io, then add the GitHub webhook (`/github-webhook/`).
5. Run `scripts/download_data.sh` and `scripts/upload_dataset.sh` (the downloader must use the official TLC trip record page, and the human confirms the licence and file list).
6. After M2 and M3, build the Kibana dashboard in the UI and export it to `observability/kibana/dashboards.ndjson`.
7. Rehearse `docs/demo-script.md`.

---

## 12. Milestones and verification

### M0: scaffolding
Create the full tree (empty files allowed), `.gitignore`, `Makefile` targets (`check`, `lint`, `test`, `up`, `down`), `ruff.toml`, `scripts/check_prereqs.sh` (verifies docker, compose, kubectl, helm, minikube, ansible, python3.11, git), README skeleton, `docs/decisions.md`, `docs/HUMAN_STEPS.md`.
Verify: `make check` and `make lint` pass.

### M1: foundation and CI
Implement `common/` (logging, config, schema stub), the dashboard with sample data (`/health`, `/ready`, `/version`, `/`, vendored Chart.js), Dockerfiles for all four services (stubs run and log a startup event for producer, worker, etl), `docker-compose.yml` with the dashboard, unit tests, the Jenkins image, compose and `casc.yaml`, and a `Jenkinsfile` with stages 1 to 5.
Verify: `pytest services` passes; `docker compose up -d dashboard` serves `/health` and `/version`; `docker build` succeeds for all four images; `docker compose -f jenkins/docker-compose.jenkins.yml up -d` starts Jenkins with both jobs created from JCasC.

### M2: deployment and observability
Implement Ansible roles `prereqs`, `vault`, `kafka`, `minio_lakefs`, `elk`, `app` (dashboard only), `site.yml`, `deploy.yml`, `teardown.yml`; extend `Jenkinsfile` with Deploy and Smoke stages; observability configs; `emit_event.sh`; `smoke_test.sh`; JSON logging verified end to end.
Verify: `ansible-lint ansible` clean; `ansible-playbook ansible/site.yml` then `deploy.yml` succeed on Minikube; `kubectl -n databranch get pods` all Ready; `scripts/smoke_test.sh <tag>` passes; a log line from the dashboard is searchable in Elasticsearch (`curl` the `_search` API).

### M3: streaming and scaling
Implement producer, ingest_worker with buffer tests, `lakefs_utils.py`, ETL without the gate (clean, curate, quality metrics, branch and merge), dashboard reading real curated data, `keda` role, ETL CronJob, `loadtest.sh` (raises the rate through the ConfigMap), `Promote data` stage, `run_etl_job.sh`, and integration tests.
Verify: integration tests pass (produce 1000 rows, Parquet lands in `raw/`, ETL produces three curated tables on `main`); `kubectl get hpa` shows the KEDA-managed HPA; running `loadtest.sh` scales workers above 1 and they scale back down after load stops; `/version` shows a real `data_commit_id`.

### M4: data branching and gate
Implement gate checks and `rules.yaml` with unit tests, ETL exit codes, `Jenkinsfile.branch`, the preview namespace flow, `cleanup_branches.sh`, `demo_bad_commit.sh`, `demo_bad_data.sh`, `docs/demo-script.md`, `docs/architecture.md`, a complete README.
Verify: integration test `test_gate_failure.py` shows bad data fails the gate and leaves `main` unchanged; running the ETL on a branch with the fare filter removed exits `2`; a valid ETL change on a feature branch passes the gate and (on `main`) merges; `main`'s `data_commit_id` changes only after a successful merge.

---

## 13. Fallbacks (log any use in `docs/decisions.md`)

- MinIO image or chart unavailable: use another S3-compatible store (for example a different maintained project) or a pinned older tag you can verify.
- Not enough memory: lower Elasticsearch heap, reduce replicas and max scale, run Vault and Jenkins outside the cluster.
- lakeFS cannot be made to work: implement prefix-based branching (a branch is a path prefix, a merge copies the prefix to `main`) behind the same `lakefs_utils` interface, and document that atomicity is lost.
- KEDA problems: use a plain CPU-based HPA on the ingest workers with the same load test.
- Vault plugin problems in Jenkins: use Jenkins credentials for the Docker Hub token, keep Vault for Ansible and pods.
- Webhook unreachable: ngrok or smee.io; do not fall back to polling for the demo.

---

## 14. Do not

- Do not add Spark, Airflow, Grafana, Superset, Terraform, Helm charts for the app itself, or any tool not listed.
- Do not use `latest` tags in deployments.
- Do not put credentials, tokens or keys in Git, images, logs or Jenkinsfiles.
- Do not skip tests or verification to finish faster.
- Do not rewrite files outside the milestone you were asked to execute.

---

## 15. Definition of done (whole project)

- A push to GitHub triggers Jenkins through the hook; Jenkins builds, tests, pushes images to Docker Hub, deploys to Kubernetes with Ansible roles, smoke tests, and promotes data.
- Refreshing the dashboard shows the new Git SHA and data commit.
- Application and pipeline logs appear in Kibana.
- Docker and Compose are used for the dev stack and integration tests.
- Vault holds the Docker Hub, MinIO and lakeFS credentials.
- KEDA-managed HPA scales ingestion under load.
- Dashboard rollouts cause no downtime; data merges are atomic.
- A bad ETL change or bad data fails the gate and never reaches `main`.
- `README.md` lets a new person reproduce everything, and `docs/demo-script.md` runs the full demo.
