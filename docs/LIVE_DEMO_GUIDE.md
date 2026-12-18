# DataBranch — Complete Live Demo Runbook (Cold Boot to Ablation)

This guide assumes **nothing is running on your computer** (fresh reboot) and walks step-by-step through starting the stack, proving live streaming data, triggering a GitHub-webhook Jenkins pipeline with tests & zero-downtime rolling update, running the bad-code / bad-data ablation demos, and showing KEDA + Kibana observability.

> **Architecture note:** DataBranch uses **isolated lakeFS data branches + automated quality gates** (not shadow deployment) to test ETL changes before merging to `main`.
>
> **One-time pre-demo Git check:** Ensure `ansible/roles/app/templates/dashboard.yml.j2` (with `preStop: sleep 5`), `ansible/roles/elk/templates/elk.yml.j2` (with `/var/lib/docker/containers` mount), `observability/kibana/dashboards.ndjson`, and `scripts/verify_zero_downtime.sh` are committed and pushed to `origin/main` so Jenkins' `Deploy` stage uses them. (Do **not** `git add .venv` if `.venv` is a WSL symlink.)

---

## Step 0: Cold-Boot Setup (Before the Demo Starts)

Run these steps after turning on your laptop so everything is live and ready before the TA arrives.

### 0.1 Start Docker Desktop & open WSL
1. Start **Docker Desktop** on Windows and wait until its status is **Engine running**.
2. Open a **WSL Ubuntu** terminal and activate the repo virtual environment:
   ```bash
   cd /mnt/c/Users/ankit/Desktop/SPE/DataBranch---GitOps-for-Big-Data-Pipelines
   source .venv/bin/activate
   ```

### 0.2 Start Minikube & Re-seed Platform (Vault is in-memory!)
> **Important:** Vault runs in `-dev` (in-memory) mode, so a laptop reboot wipes Vault secrets. Re-running `site.yml` restores Vault secrets, policies, and the `jenkins` AppRole idempotently.

```bash
minikube start --driver=docker --cpus=4 --memory=7800
ANSIBLE_CONFIG=ansible/ansible.cfg ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml
```

Verify all platform & KEDA pods are `Running` (or `Completed` for init jobs):
```bash
kubectl -n platform get pods
kubectl -n keda get pods
```

### 0.3 Ensure Dataset is in MinIO
*(MinIO uses a persistent volume, so `2024-01` usually persists across reboots; run `upload_dataset.sh` if the cluster was recreated.)*
```bash
# Optional if cluster was wiped:
# MONTHS="2024-01" ./scripts/download_data.sh
./scripts/upload_dataset.sh
```

### 0.4 Start Jenkins & Refresh Vault AppRole Credential
```bash
./scripts/jenkins_kubeconfig.sh
docker compose --env-file .env -f jenkins/docker-compose.jenkins.yml up -d
```
Because Vault restarted on reboot, print the new `role_id` / `secret_id`:
```bash
echo "Role ID:"
kubectl -n platform exec deploy/vault -- env VAULT_TOKEN=databranch-dev-root vault read -field=role_id auth/approle/role/jenkins/role-id
echo ""
echo "Secret ID:"
kubectl -n platform exec deploy/vault -- env VAULT_TOKEN=databranch-dev-root vault write -f -field=secret_id auth/approle/role/jenkins/secret-id
echo ""
```
In Jenkins (**`http://localhost:8081`**, `admin` / `change_me`):
- Go to **Manage Jenkins → Credentials → System → Global credentials (unrestricted) → `vault-approle` → Update**, and paste the new **Role ID** and **Secret ID**.

### 0.5 Start GitHub Webhook Tunnel (for Live Push Trigger)
In a separate terminal, expose Jenkins port `8081` (using `ngrok` or `smee.io`):
```bash
ngrok http 8081
```
In GitHub (**Repo → Settings → Webhooks**), ensure the webhook URL points to:
`https://<your-ngrok-domain>/github-webhook/` (Content type: `application/json`, events: `Pushes` + `Pull requests`).

### 0.6 Ensure Application Workloads Are Running
If `databranch` pods are not running yet (or after a fresh cluster), trigger `databranch-main` → **Build Now** in Jenkins (or deploy directly):
```bash
kubectl -n databranch get pods,hpa
```
*(If empty, click **Build Now** on `databranch-main` in `http://localhost:8081` and wait for it to go green.)*

### 0.7 Start Port-Forwards & Open Browser Tabs
Run port-forwards in WSL *(port `8088` is used for Dashboard so it does not collide with Windows Java on `8080`)*:
```bash
kubectl -n databranch port-forward svc/dashboard 8088:8080 >/dev/null 2>&1 &
kubectl -n platform port-forward svc/kibana 5601:5601 >/dev/null 2>&1 &
sleep 2
curl -s http://127.0.0.1:8088/version && echo ""
```
Open these **3 tabs** in your browser:
1. **Analytics Dashboard:** `http://127.0.0.1:8088`
2. **Jenkins CI/CD:** `http://localhost:8081`
3. **Kibana Observability:** `http://localhost:5601/app/dashboards#/view/databranch-overview`

---

## Stage 1: Prove the App Runs on Live Streaming Data (`~2–3 min`)

**Goal:** Prove that `producer` → Kafka → `ingest-worker` → lakeFS `main/raw/` → DuckDB ETL → lakeFS `main/curated/` → Dashboard is live and **refreshing the browser shows real changing metrics**.

### Commands to Run (Terminal)
1. Show `producer` and `ingest-worker` actively streaming and flushing batches every 30s:
   ```bash
   kubectl -n databranch logs deploy/producer --tail=5
   kubectl -n databranch logs deploy/ingest-worker --tail=5
   ```
2. Record the current Dashboard `data_commit_id` and trip counts:
   ```bash
   curl -s http://127.0.0.1:8088/version && echo ""
   curl -s http://127.0.0.1:8088/api/trip_distance_bins && echo ""
   ```
3. Show `http://127.0.0.1:8088` in the browser to the TA (note the chart heights and footer `data_commit_id`).
4. While the producer keeps streaming (~200 rows/sec = ~6,000 new rows every 30s), trigger an immediate ETL job from the CronJob template instead of waiting 10 minutes:
   ```bash
   kubectl -n databranch create job --from=cronjob/etl-periodic "etl-demo-stream-$(date +%s)"
   kubectl -n databranch get jobs -w
   ```
   *(Press `Ctrl+C` once `STATUS` shows `Complete` / `1/1`, usually ~20s.)*
5. Check `/version` and `/api/trip_distance_bins` again, then **refresh `http://127.0.0.1:8088` (`F5`)**:
   ```bash
   curl -s http://127.0.0.1:8088/version && echo ""
   curl -s http://127.0.0.1:8088/api/trip_distance_bins && echo ""
   ```

### What to Show the TA
- **Terminal:** `producer_progress` (`rows_sent` growing) and `batch_flushed` (`rows: ~6000` every 30s with per-partition `lag`).
- **Kibana (`http://localhost:5601`):** Click **Refresh** — **Ingest Throughput (Rows Flushed)** shows continuous 30s bars from live Kafka ingestion.
- **Dashboard (`http://127.0.0.1:8088`):** After refreshing the page, **`data_commit_id` in the footer has changed** and the **trip counts in all Chart.js charts increased** because newly streamed Kafka batches were ingested and merged into `main`.

### In the DataBranch UI (`http://127.0.0.1:8088`) — What to Do & What to Show
1. Stay on **Tab `1. Streaming & Analytics`** and ensure **Auto-Refresh** in the top bar is set to **`5s`** (or click **Refresh Now** after the ETL job completes).
2. **What to show:**
   - The **Top Header Pills** display `mode: lakeFS live`, the serving `pod:` name, active `image_tag`, and current `main commit`.
   - The **4 KPI Cards** (*Total Curated Trips*, *Total Revenue*, *Average Fare / Trip*, *Quality Gate Status: PASSED*) update automatically with `raw | clean | rejected` counts from `curated/_quality/metrics.json`.
   - All **4 Chart.js visualizations** (*Hourly Trips Volume*, *Revenue by Payment Type*, *Trip Distance Bins*, and *Hourly Avg Fare & Avg Distance*) update live once the ETL branch merges into `main`.
3. Switch briefly to **Tab `4. ELK Log & Event Stream`**, click **`ingest_worker`** (and then **`etl`**) filter chips, and show live `batch_flushed` and `etl_finished` structured events streaming inside the UI.

---

## Stage 2: GitHub Push → Webhook → Full Jenkins Pipeline & Tests (`~5–7 min`)

**Goal:** Show GitOps delivery end-to-end: a 1-line code change pushed to GitHub triggers Jenkins automatically via webhook, runs unit + integration tests, builds/pushes tagged Docker images using Vault credentials, deploys with Ansible, smoke tests, and promotes data.

### Commands to Run (Terminal)
1. Make a visible 1-line UI change in `services/dashboard/src/main.py` (e.g., bump `APP_TITLE`):
   ```bash
   sed -i 's/APP_TITLE = ".*"/APP_TITLE = "DataBranch Live Analytics (Demo)"/' services/dashboard/src/main.py
   git diff services/dashboard/src/main.py
   ```
2. Commit and push to `main`:
   ```bash
   git add services/dashboard/src/main.py
   git commit -m "Demo: update dashboard title"
   git push origin main
   ```

### What to Show the TA (Jenkins UI → `http://localhost:8081`)
1. Open **`databranch-main`** in Jenkins — point out the new build triggered **automatically by the GitHub webhook** (check the build cause: `Started by GitHub push`).
2. Open **Console Output** as the pipeline progresses and highlight each stage:
   - **`Checkout`:** Checks out the exact new commit SHA and emits `pipeline_started` to Logstash.
   - **`Unit tests`:** Show `ruff check .` (`All checks passed!`) and `pytest services` (`32 passed`).
   - **`Integration tests`:** Show `docker compose -f docker-compose.test.yml up -d --wait` spinning up real Kafka, MinIO, and lakeFS containers, running `pytest tests/integration` (`3 passed`: end-to-end streaming pipeline + bad-data & bad-code gate failures), and tearing down cleanly.
   - **`Build images` & `Push to Docker Hub`:** Builds all 4 service images tagged with the 7-char Git SHA (`$IMAGE_TAG`), fetches Docker Hub credentials securely from HashiCorp Vault (`withVault`), and pushes.
   - **`Deploy`:** Runs `ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml` (fetches MinIO & lakeFS secrets from Vault via `community.hashi_vault`, deploys 2-replica `dashboard` with `RollingUpdate`).
   - **`Smoke test`:** Runs `scripts/smoke_test.sh`, confirming `/health` is `200` and `/version` reports the new `image_tag`.
   - **`Promote data`:** Runs `scripts/run_etl_job.sh` on a new lakeFS branch, passes all gate checks, and merges atomically into `main`.

### In the DataBranch UI (`http://127.0.0.1:8088`) — What to Do & What to Show
1. After Jenkins finishes `Deploy` & `Smoke test`, refresh **`http://127.0.0.1:8088`** (`F5`).
2. **What to show:**
   - The **Top Header Title** immediately displays the new `APP_TITLE` (`DataBranch Live Analytics (Demo)`), and the header & footer `git_sha` / `image_tag` / `built_at` match the pushed Git commit.
   - Switch to **Tab `2. lakeFS Branches & Quality Gate`** and click **Reload Branches** to show the newly created `etl-run-*` branch from Jenkins' `Promote data` stage with `PASSED` status.
   - Switch to **Tab `4. ELK Log & Event Stream`**, click the **`jenkins`** filter chip, and point out the `pipeline_started`, `deploy_done`, and `pipeline_finished` events logged by the CI/CD run.

---

## Stage 3: Prove Zero-Downtime Rolling Update (`~1 min`)

**Goal:** Prove that updating the Dashboard across its 2 Kubernetes replicas drops **0 requests** (`RollingUpdate` with `maxUnavailable: 0`, `maxSurge: 1`, `readinessProbe`, and `lifecycle.preStop: sleep 5`).

*(Tip: You can run `./scripts/verify_zero_downtime.sh` during the `Deploy` stage above, OR run it right after Stage 2 completes to demonstrate a live rolling restart under continuous HTTP probing.)*

### Commands to Run (Terminal)
```bash
./scripts/verify_zero_downtime.sh
```
Then refresh the Dashboard in your browser (`http://127.0.0.1:8088`).

### What to Show the TA
- **Terminal:** Continuous prober sends requests every `0.2s` to Kubernetes NodePort `30808` while `deployment/dashboard` rolls out one pod at a time, ending with:
  ```text
  Zero-downtime rollout probe results:
  {"total": ..., "failed": 0}
  PASS: 0 failed requests during dashboard RollingUpdate.
  ```
- **Dashboard (`http://127.0.0.1:8088`):** Refresh shows the new header (`DataBranch Live Analytics (Demo)`), new `git_sha`, and new 7-char `image_tag` matching the commit you pushed.

### In the DataBranch UI (`http://127.0.0.1:8088`) — What to Do & What to Show
1. **Before** running `./scripts/verify_zero_downtime.sh` in the terminal, open **Tab `3. Cluster, KEDA HPA & Rollout`** in the DataBranch UI.
2. Under **Live Zero-Downtime Rollout Monitor (`/api/probe`)**, click **`Start Live Probe`** (and confirm **Auto-Refresh** is `5s`).
3. Now run `./scripts/verify_zero_downtime.sh` in the terminal.
4. **What to show:**
   - Watch the browser's **Total Probes** counter climb every `500ms` while **Failed Requests** remains strictly **`0`** (green), with the **HTTP 200 Latency (ms)** Chart.js sparkline staying steady.
   - Point out `[REPLICA SWITCH]` entries in the **Probe Log** and **Pods Observed: `2`** as Kubernetes rotates the 2 `dashboard` pods (`RollingUpdate maxUnavailable: 0, maxSurge: 1`).
   - Click **`Stop`** once the rollout completes, and refresh (`F5`) to confirm the updated header and `image_tag`.

---

## Stage 4: KEDA Autoscaling Under Burst Load (`~3 min`)

**Goal:** Show KEDA watching Kafka consumer group lag (`lagThreshold: 5000`) and scaling `ingest-worker` pods up (`1 → 5`) and back down (`5 → 1`) with zero pod restarts on the producer.

### Commands to Run (Terminal)
```bash
./scripts/loadtest.sh 5000 120
```

### What to Show the TA
- **Terminal:**
  - `producer-config` ConfigMap patched to `5000` rows/sec (hot-reloaded by `producer` within 5s).
  - `kubectl get hpa` shows lag crossing `5k` (`7892/5k`, `15k/5k`) and `ingest-worker` scaling `1 → 2 → 5` replicas.
  - Once the rate returns to `200` rows/sec, `ingest-worker` drains lag and scales back down `5 → 2 → 1` (`Load test complete (peak replicas seen: 5).`).

### In the DataBranch UI (`http://127.0.0.1:8088`) — What to Do & What to Show
1. Keep **Tab `3. Cluster, KEDA HPA & Rollout`** open with **Auto-Refresh = `5s`** while running `./scripts/loadtest.sh 5000 120`.
2. **What to show:**
   - **Platform Services Health** pills at the top (`lakefs: healthy`, `minio: healthy`, `elasticsearch: healthy`, `vault: healthy`).
   - **Producer Rate (ConfigMap Hot-Reload)** card flips from `200 rows/s` to **`5,000 rows/s`** with zero restarts on the `producer` pod.
   - **KEDA Kafka Lag HPA** progress bar fills past the `5,000` threshold (`7,892 / 5,000`, `15,000 / 5,000`) and turns amber.
   - **Ingest Worker Replicas (`1–5`)** visual meter lights up from **`1 / 5` → `2 / 5` → `5 / 5`** and the **Kubernetes Pods (`databranch`)** table lists all 5 `ingest-worker-*` pods `Running`, then scales back down to `1 / 5` after the burst ends.

---

## Stage 5: Ablation Demos — Quality Gate Rejecting Bad Code & Bad Data (`~3 min`)

**Goal:** Prove that neither broken ETL code nor corrupt input data can ever reach production `main` on lakeFS.

### 5A. Bad Code Commit (`demo_bad_commit.sh`)
Removes the `AND fare_amount >= 0` cleaning filter in an isolated temporary copy of `services/` and runs ETL with `--merge-if-pass`:
```bash
./scripts/demo_bad_commit.sh
```
**What to show the TA (Terminal):**
- `gate_result` JSON shows `"passed": false`, `"failed_rules": ["min_fare_amount"]` (e.g., negative `min_fare` value).
- `ETL exit code: 2`
- `lakeFS main commit before bad ETL run == lakeFS main commit after bad ETL run` (production `main` is untouched).

### 5B. Bad Data Injection (`demo_bad_data.sh`)
Injects `> 10%` synthetic corrupt rows (`trip_distance = -5.0`, `fare_amount = -25.0`) onto an isolated lakeFS branch and runs ETL with `--merge-if-pass`:
```bash
./scripts/demo_bad_data.sh
```
**What to show the TA (Terminal + Dashboard):**
- `gate_result` JSON shows `"passed": false`, `"failed_rules": ["max_rejected_ratio"]` (`> 0.05` / `~0.153`).
- `ETL exit code: 2` and `lakeFS main commit before == after`.
- Run `curl -s http://127.0.0.1:8088/version` (or refresh the Dashboard) to prove `data_commit_id` did **not** change.

### 5C. Clean Up Demo Branches
```bash
./scripts/cleanup_branches.sh --prefix demo-
```

### In the DataBranch UI (`http://127.0.0.1:8088`) — What to Do & What to Show *(Run BEFORE `cleanup_branches.sh`!)*
1. After running `demo_bad_commit.sh` and `demo_bad_data.sh` (before cleaning up the `demo-*` branches), open **Tab `2. lakeFS Branches & Quality Gate`** and click **`Reload Branches`**.
2. **What to show on the Branch Table & Production Lock Banner:**
   - The **Production Branch Protection** banner shows `main`'s commit ID stayed **completely unchanged**.
   - Both `demo-bad-commit-*` and `demo-bad-data-*` appear in the **lakeFS Branches & Gate Status** table with red **`FAILED`** badges and their exact `Failed Rules` (`min_fare_amount` and `max_rejected_ratio`).
3. Click **`Inspect`** on the `demo-bad-commit-*` row (and then on the `demo-bad-data-*` row):
   - Show the **Quality Gate Evaluation** table below failing `min_fare_amount` (`-700.0` vs threshold `0`) for bad code, and failing `max_rejected_ratio` (`~0.153` vs threshold `0.05`) for bad data.
   - Point out the **Rejected Rows Breakdown by Reason** bar chart (`negative_fare`, `bad_distance`, `bad_time_order`) updating for that isolated branch.
   - Switch back to **`main`** via the **Inspect Branch** dropdown (or click `Inspect` on `main`) to show production analytics remain clean and `PASSED`, then run `./scripts/cleanup_branches.sh --prefix demo-`.

---

## Stage 6: Unified Observability in Kibana (`~1 min`)

**Open `http://localhost:5601/app/dashboards#/view/databranch-overview`**, set the time picker to **Last 1 hour**, and click **Refresh**.

### What to Show the TA (Kibana UI)
- **Ingest Throughput (Rows Flushed):** Steady `~6,000` rows/30s baseline plus the large burst spike from Stage 4 (`loadtest.sh`).
- **Consumer Lag & Active Ingest Workers:** Lag spike and worker pod count rising `1 → 5` and returning to `1`.
- **ETL Runs & Durations (s):** Duration per `etl-cron-*` / `etl-run-*` branch.
- **Quality Gate Pass vs Fail & Jenkins Pipeline Runs by Status:** Visual summary of passed/failed runs.
- **lakeFS Branch Creations & Merges:** `branch_created` and `branch_merged` timeline.
- **ETL Runs & Snapshot Provenance:** Table of `etl` events (`event`, `branch`, `image_tag`, `duration_s`, `rows_raw`, `rows_clean`).

### In the DataBranch UI (`http://127.0.0.1:8088`) — What to Do & What to Show
1. Open **Tab `4. ELK Log & Event Stream`** inside the DataBranch UI alongside Kibana.
2. Click the **`All`**, **`ingest_worker`**, **`etl`**, and **`jenkins`** filter chips and test the Event dropdown (`batch_flushed`, `gate_result`, `deploy_done`).
3. **What to show:** Live logs queried directly from Elasticsearch `databranch-logs-*` inside the application UI—confirming unified observability across streaming, ETL quality gates, and Jenkins CI/CD—complemented by Kibana (`http://localhost:5601`) for historical Lens time-series charts.
