# DataBranch

GitOps-for-Big-Data streaming platform built on Kubernetes (Minikube), Apache Kafka, lakeFS, MinIO, DuckDB, FastAPI, KEDA, HashiCorp Vault, Ansible, Jenkins, and ELK.

Code changes flow through Git → Jenkins → Docker Hub → Ansible/K8s. Data changes flow through Kafka → KEDA-scaled ingest workers → lakeFS `main/raw/` → DuckDB ETL on isolated lakeFS branches → automated quality gates → atomic merge to `main` → Chart.js dashboard.

See [docs/architecture.md](docs/architecture.md) for architecture diagrams and component details, and [docs/demo-script.md](docs/demo-script.md) for the live demo walkthrough.

---

## Prerequisites

Verify required host tools (`docker`, `docker compose`, `kubectl`, `helm`, `minikube`, `ansible`, `python3.11`, `git`):

```bash
./scripts/check_prereqs.sh --strict
```

Create a Python virtual environment and install dev/test dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pytest ruff ansible-lint kubernetes hvac
for req in services/*/requirements.txt; do pip install -r "$req"; done
```

---

## Local Development (Docker Compose)

1. Copy `.env.example` to `.env` and set your `DOCKERHUB_USER` and local credentials:
   ```bash
   cp .env.example .env
   ```
2. Start core stack (`kafka`, `minio`, `lakefs`, `dashboard` on port `8080`):
   ```bash
   make up
   ```
   Include `--profile streaming` to also run `producer` and `ingest_worker`:
   ```bash
   docker compose --profile streaming up -d
   ```
3. Run unit tests & lint:
   ```bash
   make lint
   make test
   ```
4. Run full end-to-end integration tests (`test_pipeline.py` + `test_gate_failure.py`) against `docker-compose.test.yml`:
   ```bash
   docker compose -f docker-compose.test.yml up -d --wait
   PYTHONPATH=services pytest -v tests/integration
   docker compose -f docker-compose.test.yml down -v
   ```

---

## Full Minikube + Jenkins Bootstrap

Complete manual steps in [docs/HUMAN_STEPS.md](docs/HUMAN_STEPS.md) first (Docker Hub access token, GitHub webhook tunnel), then:

### 1. Start Minikube
```bash
minikube start --driver=docker --cpus=6 --memory=7800
minikube addons enable default-storageclass
minikube addons enable storage-provisioner
```
*(Or allocate `10240` MB RAM if host Docker Desktop memory permits.)*

### 2. Configure Secrets & Bootstrap Platform
```bash
cp ansible/secrets.local.yml.example ansible/secrets.local.yml
# Edit ansible/secrets.local.yml with your Docker Hub token, MinIO keys, and lakeFS keys

ansible-galaxy collection install -r ansible/requirements.yml
ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml
```
This provisions `prereqs`, `vault` (KV v2 + AppRole), `kafka` (`trips`, 6 partitions), `minio_lakefs` (buckets + `databranch` repo), `keda` (Helm), and `elk` (Elasticsearch, Logstash, Kibana, Filebeat).

### 3. Upload Dataset (NYC TLC Yellow Taxi Parquet)
```bash
MONTHS="2024-01" ./scripts/download_data.sh
./scripts/upload_dataset.sh
```

### 4. Start Jenkins with JCasC
```bash
./scripts/jenkins_kubeconfig.sh
docker compose --env-file .env -f jenkins/docker-compose.jenkins.yml up -d --build
```
Create a Vault AppRole secret in Jenkins credentials (`vault-approle`) matching role `jenkins` from Vault, then run `databranch-main` (on `http://localhost:8081`) or deploy directly via Ansible:
```bash
ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml \
  -e "image_tag=$(git rev-parse --short=7 HEAD)" \
  -e "dockerhub_user=${DOCKERHUB_USER}"
```

---

## Operations & Verification Commands

- **Smoke test dashboard**: `./scripts/smoke_test.sh <image_tag>`
- **Load test & KEDA autoscaling**: `./scripts/loadtest.sh 5000 120`
- **Manual ETL promotion job**: `DOCKERHUB_USER=<user> ./scripts/run_etl_job.sh manual-run merge <image_tag> databranch`
- **Bad ETL commit demo (exits `2`, leaves `main` unchanged)**: `./scripts/demo_bad_commit.sh`
- **Bad data injection demo (exits `2`, leaves `main` unchanged)**: `./scripts/demo_bad_data.sh`
- **Cleanup stale lakeFS branches**: `./scripts/cleanup_branches.sh --dry-run`
- **Teardown cluster namespaces**: `ansible-playbook -i ansible/inventory/hosts.yml ansible/teardown.yml`

---

## Repository Layout

```text
services/
  common/         # Config, JSON logging, schema normalization, MinIO/lakeFS/DuckDB helpers
  producer/       # Rate-limited Parquet -> Kafka replay producer
  ingest_worker/  # Manual-commit Kafka consumer buffering Parquet to lakeFS main/raw/
  etl/            # DuckDB clean/curate/quality transforms + YAML quality gate
  dashboard/      # FastAPI + vendored Chart.js UI querying lakeFS main/curated/
tests/
  integration/    # Compose-backed end-to-end pipeline & gate failure tests
ansible/          # site.yml (platform), deploy.yml (apps), teardown.yml
jenkins/          # Custom Jenkins LTS Dockerfile, plugins.txt, JCasC, compose
observability/    # Filebeat, Logstash, Kibana guides & dashboards
scripts/          # Operational, ETL job, dataset, loadtest, and demo scripts
docs/             # Architecture, decisions log, human steps, demo script
```
