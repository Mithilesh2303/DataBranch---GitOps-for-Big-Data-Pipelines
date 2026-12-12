# DataBranch Live Demo Script

Run-through script demonstrating GitOps delivery, autoscaling, data branching, and automated quality gates.

## Pre-Demo Check
Ensure Minikube, Jenkins (`http://localhost:8081`), webhook forwarder (`ngrok`/`smee.io`), and port-forwards are active:
```bash
kubectl -n platform get pods
kubectl -n databranch get pods,hpa
kubectl -n keda get pods
```
In separate terminals, keep port-forwards open if not accessing Minikube IP directly:
```bash
kubectl -n databranch port-forward svc/dashboard 8080:8080
kubectl -n platform port-forward svc/kibana 5601:5601
```

---

## 1. Live Dashboard & Provenance (`~1 min`)
1. Open `http://localhost:8080` in a browser and `http://localhost:8080/version`.
2. Highlight:
   - Three curated Chart.js charts backed by DuckDB querying lakeFS `main`.
   - Footer displaying exact `git_sha`, `image_tag`, `built_at`, and lakeFS `data_commit_id`.

## 2. Streaming & KEDA Autoscaling (`~3 min`)
1. Show current replica count (`1`):
   ```bash
   kubectl -n databranch get hpa,deploy/ingest-worker
   ```
2. Trigger load spike without restarting the producer (`ConfigMap` hot reload):
   ```bash
   ./scripts/loadtest.sh 5000 120
   ```
3. Point out lag crossing `5k` threshold, `ingest-worker` scaling up (`1 -> 2 -> ... -> 5`), then scaling back down to `1` once `producer-config` returns to `200` rows/sec.

## 3. Zero-Downtime GitOps Rollout (`~3 min`)
1. Edit the 1-line `APP_TITLE` constant in `services/dashboard/src/main.py`, commit, and push to `main`.
2. Show GitHub webhook triggering `databranch-main` in Jenkins (`http://localhost:8081`):
   - Unit tests (`ruff` + `pytest`)
   - Integration tests (`docker-compose.test.yml`)
   - Build & Push tagged by 7-char SHA (Docker Hub creds fetched from Vault)
   - Ansible `deploy.yml` rolling update (`maxUnavailable: 0`)
   - Smoke test & `Promote data` stage
3. Refresh `http://localhost:8080` -> new header, new `git_sha`, new `image_tag`, zero downtime.

## 4. Bad Code Change Blocked by Data Gate (`~2 min`)
Demonstrate removing the `fare_amount >= 0` cleaning rule on an isolated branch:
```bash
./scripts/demo_bad_commit.sh
```
Show:
- Negative `min_fare_amount` check fails (`gate_result` JSON printed).
- ETL exits with code **`2`** and refuses to merge.
- `lakeFS main commit before == after` (`data_commit_id` on `/version` stays unchanged).

*(For a feature-branch Jenkins demo, push a branch with the filter removed to trigger `databranch-branches` / `Jenkinsfile.branch` in `databranch-preview`, showing the failed build and archived gate/diff JSON.)*

## 5. Bad Data Blocked by Quality Gate (`~2 min`)
Inject >10% corrupt trip rows onto a demo lakeFS branch and run the gate:
```bash
./scripts/demo_bad_data.sh
```
Show:
- `max_rejected_ratio` (`> 0.05`) fails, exits **`2`**, and leaves `main` untouched.

## 6. Observability in Kibana (`~1 min`)
1. Open `http://localhost:5601` -> **Discover** / Dashboard (`databranch-logs-*`).
2. Filter by `service: "ingest_worker"`, `service: "etl"`, `source: "jenkins"`, and `event: "gate_result"` to show unified logs for every demo step above.

## Cleanup Demo Branches
```bash
./scripts/cleanup_branches.sh --prefix demo-
```
