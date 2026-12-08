# Kibana Dashboard Setup (Human Step)

1. Open Kibana (`minikube service -n platform kibana` or `kubectl -n platform port-forward svc/kibana 5601:5601`).
2. Confirm the `databranch-logs-*` data view exists (or create it in **Stack Management → Data Views**).
3. Create a dashboard with the following panels:
   - **Ingest throughput over time**: Lens line/bar chart of `sum(rows)` where `event: "batch_flushed"` over `@timestamp`.
   - **Consumer lag and active worker count**: Lens chart of `lag.*` fields and unique `pod.keyword` count for `service: "ingest_worker"`.
   - **ETL runs and durations**: Lens bar chart of `duration_s` where `event: "etl_finished"`.
   - **Gate pass versus fail**: Lens pie/bar chart of `passed` where `event: "gate_result"`.
   - **Pipeline builds by status**: Lens bar chart of `status.keyword` where `source: "jenkins"`.
   - **Branch creations and merges**: Lens count/timeline for `event: "branch_created"` and `event: "branch_merged"`.
   - **Error count by service**: Lens bar chart of `count()` filtered by `level: "ERROR"` grouped by `service.keyword`.
4. Export the dashboard via **Stack Management → Saved Objects → Export** to `observability/kibana/dashboards.ndjson`.
5. Run `./scripts/import_kibana.sh` to re-import after cluster recreation.
