# Architecture & Implementation Decisions

This file records every non-obvious choice, pinned version rationale, and any fallback used from `DATABRANCH_AGENT_SPEC.md`.

## M0: Scaffolding

- **Local Python virtual environment (`.venv`)**: Created using host `python3` (Python 3.14.5) with `ruff==0.17.6` and `pytest==9.2.0` installed locally for `make lint` and `make test`. Container images will still pin `python:3.11-slim` as required by the spec.
- **`scripts/check_prereqs.sh` default mode**: Prints `[OK]` / `[MISSING]` for all 8 required tools (`docker`, `docker compose`, `kubectl`, `helm`, `minikube`, `ansible`, `python3.11`, `git`) and exits `0` by default (use `--strict` to exit `1` on missing tools) so `make check` can run cleanly during early milestones before cluster tools are installed.

## M1: Foundation and CI

- **Pinned Python packages** (verified via PyPI JSON API): `fastapi==0.165.2`, `uvicorn==0.56.0`, `jinja2==3.1.6`, `httpx==0.29.0`, `pyarrow==26.0.1`, `pytest==9.2.0`, `ruff==0.17.6`.
- **Vendored Chart.js**: Downloaded `chart.umd.min.js` (`4.4.8`) from jsDelivr into `services/dashboard/src/static/chart.umd.min.js` so no external CDN is required at runtime.
- **Pinned Jenkins plugins** (verified via `updates.jenkins.io` for Jenkins `2.528.2-lts-jdk17`): `workflow-aggregator:608.v67378e9d3db_1`, `git:5.11.0`, `github:1.48.0`, `github-branch-source:1917.v9ee8a_39b_3d0d`, `docker-workflow:647.vf474049b_b_303`, `hashicorp-vault-plugin:384.vda_86ec66c537`, `credentials-binding:728.v902a_273b_8947`, `configuration-as-code:2036.v0b_c2de701dcb_`, `job-dsl:3759.v91c1108cc4dd`, `timestamper:1.30`.
- **Jenkins host port**: Mapped `8081:8080` in `jenkins/docker-compose.jenkins.yml` so Jenkins does not collide with the local dashboard on port `8080`.
- **Jenkins network**: `jenkins/docker-compose.jenkins.yml` attaches to external network `minikube` per spec; `minikube start` must be run before bringing up Jenkins on the `minikube` network.

## M2: Deployment and Observability

- **MinIO image fallback**: Official `minio/minio` on Docker Hub (404) and `quay.io/minio/minio` (401) are no longer publicly distributed. Used Chainguard's `cgr.dev/chainguard/minio:latest` and `cgr.dev/chainguard/minio-client:latest` (verified via `docker manifest inspect`, amd64/arm64 multi-arch).
- **Pinned platform images** (verified via `docker manifest inspect`): `hashicorp/vault:1.18.3`, `apache/kafka:3.9.0`, `treeverse/lakefs:1.49.0`, Elastic stack `8.17.3` (`elasticsearch`, `logstash`, `kibana`, `filebeat`).
- **Pinned Ansible collections**: `kubernetes.core: 6.6.0`, `community.hashi_vault: 7.1.0`.
- **Single-laptop memory tuning**: Set Elasticsearch `ES_JAVA_OPTS=-Xms512m -Xmx512m` (1Gi memory limit) so the full platform + ELK stack fits inside Docker Desktop's ~7.8 GB memory limit.
- **Vault access in Ansible**: `vault` role uses `kubernetes.core.k8s_exec` inside the cluster (independent of macOS NodePort routing), while `app` role uses `community.hashi_vault.hashi_vault` lookup against `VAULT_ADDR` (defaulting to `http://127.0.0.1:8200` for port-forward or Minikube NodePort `30820` inside Jenkins).

## M3: Streaming and Scaling

- **Pinned M3 Python packages** (verified via `pip index versions`): `confluent-kafka==2.16.2`, `boto3==1.44.23`, `lakefs==0.17.0`, `duckdb==2.0.1`, `pyyaml==6.0.4`.
- **DuckDB 2.0.1 `httpfs` & Arrow API**: `INSTALL httpfs; LOAD httpfs;` runs in `etl/Dockerfile` and `dashboard/Dockerfile` after switching to `USER appuser` so the extension lives in `/home/appuser/.duckdb` with zero runtime downloads. DuckDB 2.0.1 uses `con.sql(...).to_arrow_table()` instead of removed `fetch_arrow_table()`.
- **KEDA Helm chart**: Pinned `kedacore/keda` `2.21.1` (verified via `helm search repo` and `docker manifest inspect ghcr.io/kedacore/keda:2.21.1`) installed in namespace `keda`, with `advanced.horizontalPodAutoscalerConfig.behavior.scaleDown.stabilizationWindowSeconds: 30` on `ScaledObject` `ingest-worker-scaler` so scale-down verifies cleanly without a 5-minute HPA wait.
- **Integration test network**: `docker-compose.test.yml` uses named network `databranch_test` and dual Kafka listeners (`kafka:9092` internal + `127.0.0.1:19092` external) so tests run identically from the host and from inside the `databranch-jenkins` container.

## M4: Data Branching and Quality Gate

- **DuckDB spill & lakeFS memory hardening**: Set `temp_directory='/tmp/duckdb_tmp'`, `memory_limit='256MB'`, `threads=1`, `http_retries=5` in `services/common/storage.py`, bumped `lakefs` and `etl` limits to `1Gi`, and added pre-merge `commit("main")` + dirty-branch retry in `run_etl.py` so continuous ingestion never conflicts with ETL merges.
- **Loop timestamp jitter**: Added microsecond offset (`loop_index` µs) in `producer.py` when `LOOP=true` repeats across dataset passes so continuous replays keep timestamps distinct for `max_duplicate_ratio: 0.01` without altering chronological order or dates.
- **Preview namespace secret provisioning**: Added `databranch-secrets` to `namespace_preview` (`databranch-preview`) in `ansible/roles/app/templates/dashboard.yml.j2` (and defensive copy in `Jenkinsfile.branch`) so feature-branch ETL jobs run cleanly without pulling credentials into Git.
- **Standalone bad-commit & bad-data demo scripts**: `scripts/demo_bad_commit.sh` clones `services/` into a temp directory (`mktemp -d`) to strip `fare_amount >= 0` without mutating the user's working tree, and `scripts/demo_bad_data.sh` injects proportional dirty rows on an isolated lakeFS branch to fail `max_rejected_ratio` cleanly with exit code `2` while leaving `main` unchanged.
