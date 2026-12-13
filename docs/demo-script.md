# DataBranch Live Demo Script

End-to-end presenter runbook covering cold-boot setup, live streaming ETL, GitOps delivery with zero downtime, KEDA autoscaling, automated data-quality gates, and unified ELK observability.

---

## Step 0: Cold-Boot Setup *(Run Before Demo)*

Run these checks on your laptop before presenting.

### 0.1 Start Minikube & Bootstrap Platform
Ensure Docker is running and activate the project virtual environment:
```bash
source .venv/bin/activate
minikube start --driver=docker
ANSIBLE_CONFIG=ansible/ansible.cfg ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml
```
> **Note:** Vault runs in `-dev` in-memory mode. Re-running `site.yml` after a Minikube restart re-seeds Vault secrets, policies, and the `jenkins` AppRole automatically.

Verify platform and KEDA pods are ready:
```bash
kubectl -n platform get pods
kubectl -n keda get pods
```

### 0.2 Ensure Dataset in MinIO & Seed Kibana Dashboards
If MinIO does not yet hold the sample dataset:
```bash
# If data/raw is empty:
# MONTHS="2024-01" ./scripts/download_data.sh
./scripts/upload_dataset.sh
```
Import saved Kibana dashboards (`observability/kibana/dashboards.ndjson`):
```bash
./scripts/import_kibana.sh
```

### 0.3 Start Jenkins & Refresh Vault AppRole Credentials
```bash
./scripts/jenkins_kubeconfig.sh
docker compose --env-file .env -f jenkins/docker-compose.jenkins.yml up -d
```
Fetch the live Vault `role_id` and generate a fresh `secret_id`:
```bash
kubectl -n platform exec deploy/vault -- env VAULT_TOKEN=databranch-dev-root vault read -field=role_id auth/approle/role/jenkins/role-id
kubectl -n platform exec deploy/vault -- env VAULT_TOKEN=databranch-dev-root vault write -f -field=secret_id auth/approle/role/jenkins/secret-id
```
In Jenkins (`http://localhost:8081`) → **Manage Jenkins → Credentials → `vault-approle`**, update **Username** (`role_id`) and **Password** (`secret_id`).

### 0.4 Expose Webhook & Verify `databranch` Workloads
Start a tunnel to Jenkins and point your GitHub repo webhook (`Pushes` + `Pull requests`, `application/json`) to `https://<tunnel-host>/github-webhook/`:
```bash
ngrok http 8081
```
Check `databranch` workloads (if empty, click **Build Now** on `databranch-main` once before going live):
```bash
kubectl -n databranch get pods,hpa
```

### 0.5 Open Port-Forwards & Browser Tabs
Keep port-forwards open in separate terminals:
```bash
kubectl -n databranch port-forward svc/dashboard 8080:8080
kubectl -n platform port-forward svc/kibana 5601:5601
```
Open 3 browser tabs:
1. **Dashboard**: `http://localhost:8080`
2. **Jenkins**: `http://localhost:8081`
3. **Kibana Overview**: `http://localhost:5601/app/dashboards#/view/databranch-overview`

---

## Stage 1: Live Streaming Pipeline & Provenance (`~2–3 min`)

1. Open `http://localhost:8080`, `http://localhost:8080/version`, and `http://localhost:8080/api/trip_distance_bins`.
2. Highlight:
   - Three Chart.js charts powered by DuckDB querying lakeFS `main`.
   - Provenance footer showing exact `git_sha`, `image_tag`, `built_at`, and lakeFS `data_commit_id`.
3. Tail live streaming pods to show continuous Kafka → lakeFS micro-batch ingestion:
   ```bash
   kubectl -n databranch logs -f deploy/producer --tail=20
   kubectl -n databranch logs -f deploy/ingest-worker --tail=20
   ```
4. Trigger an immediate ETL batch from the CronJob instead of waiting for the schedule:
   ```bash
   kubectl -n databranch create job --from=cronjob/etl-periodic "etl-demo-stream-$(date +%s)"
   kubectl -n databranch get jobs -w
   ```
5. Re-check `/version` and `/api/trip_distance_bins`, then refresh `http://localhost:8080` — point out the new `data_commit_id` and updated chart counts.

---

## Stage 2: GitHub Push → Webhook → Full Jenkins Pipeline (`~5–7 min`)

1. Make a 1-line edit to `APP_TITLE` in `services/dashboard/src/main.py` (e.g., `"DataBranch Live Demo"`), commit, and push to `main`:
   ```bash
   git add services/dashboard/src/main.py
   git commit -m "demo: update dashboard title"
   git push origin main
   ```
2. Switch to Jenkins (`http://localhost:8081`) and show the webhook-triggered `databranch-main` run walking through all **8 stages**:
   - **Checkout**: resolves 7-char `GIT_SHA` tag
   - **Unit tests**: `ruff check .` + `pytest` (30 passed)
   - **Integration tests**: `docker-compose.test.yml` (Redpanda + MinIO + lakeFS, 3 passed)
   - **Build images**: builds all 4 service images
   - **Push to Docker Hub**: fetches credentials dynamically from Vault via AppRole
   - **Deploy**: runs `ansible/deploy.yml` rolling update in `databranch`
   - **Smoke test**: executes `scripts/smoke_test.sh`
   - **Promote data**: runs `scripts/run_etl_job.sh` on Kubernetes

---

## Stage 3: Zero-Downtime Rolling Update Proof (`~1 min`)

1. Run the continuous HTTP prober across a `deployment/dashboard` rolling restart (`maxUnavailable: 0`, `maxSurge: 1`, `readinessProbe`, `preStop: sleep 5`):
   ```bash
   bash ./scripts/verify_zero_downtime.sh
   ```
   *(If probing over port-forward instead of Minikube NodePort, run with `DASHBOARD_URL=http://localhost:8080 bash ./scripts/verify_zero_downtime.sh`.)*
2. Point out `0` failed requests across the rollout.
3. Refresh `http://localhost:8080` → updated `APP_TITLE`, new `git_sha`, and new `image_tag` with zero dropped connections.

---

## Stage 4: Streaming Burst & KEDA Autoscaling (`~3 min`)

1. Show baseline replica count (`1`):
   ```bash
   kubectl -n databranch get hpa/keda-hpa-ingest-worker-scaler deploy/ingest-worker
   ```
2. Trigger a load spike without restarting the producer (`ConfigMap` hot reload):
   ```bash
   ./scripts/loadtest.sh 5000 120
   ```
3. Point out Kafka consumer lag crossing the `5k` threshold, `ingest-worker` scaling up (`1 -> 2 -> ... -> 5`), and scaling back down to `1` once `producer-config` returns to `200` rows/sec.

---

## Stage 5: Quality Gate Ablations — Bad Code & Bad Data Blocked (`~3 min`)

### 5A. Bad Code Change Blocked (`~1.5 min`)
Demonstrate removing the `fare_amount >= 0` cleaning rule on an isolated branch:
```bash
./scripts/demo_bad_commit.sh
```
Show:
- Negative `min_fare_amount` check fails (`gate_result` JSON printed).
- ETL exits with code **`2`** and refuses to merge.
- `lakeFS main commit before == after` (`data_commit_id` on `/version` stays unchanged).

*(Optional feature-branch Jenkins demo: push a branch with the filter removed to trigger `databranch-branches` / `Jenkinsfile.branch` in `databranch-preview`, showing the failed build and archived gate/diff JSON.)*

### 5B. Bad Data Blocked (`~1.5 min`)
Inject >10% corrupt trip rows onto a demo lakeFS branch and run the gate:
```bash
./scripts/demo_bad_data.sh
```
Show:
- `max_rejected_ratio` (`> 0.05`) fails, exits **`2`**, and leaves `main` untouched.

### 5C. Cleanup Demo Branches
```bash
./scripts/cleanup_branches.sh --prefix demo-
```

---

## Stage 6: Unified Observability in Kibana (`~1 min`)

1. Open `http://localhost:5601/app/dashboards#/view/databranch-overview` (or **Discover** on `databranch-logs-*`).
2. Highlight the unified logs and 6 dashboard panels across every stage just demonstrated:
   - **Ingest Throughput & Consumer Lag / Active Workers** (`service: "ingest_worker"`)
   - **ETL Runs & Durations** (`service: "etl"`)
   - **Gate Pass vs Fail** (`event: "gate_result"`)
   - **Pipeline Runs** (`source: "jenkins"`)
   - **lakeFS Branch Creations & Merges**
