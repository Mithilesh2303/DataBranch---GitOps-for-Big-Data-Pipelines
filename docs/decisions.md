# Architecture & Implementation Decisions

This file records every non-obvious choice, pinned version rationale, and any fallback used from `DATABRANCH_AGENT_SPEC.md`.

## M0: Scaffolding

- **Local Python virtual environment (`.venv`)**: Created using host `python3` (Python 3.14.5) with `ruff==0.17.6` and `pytest==9.2.0` installed locally for `make lint` and `make test`. Container images will still pin `python:3.11-slim` as required by the spec.
- **`scripts/check_prereqs.sh` default mode**: Prints `[OK]` / `[MISSING]` for all 8 required tools (`docker`, `docker compose`, `kubectl`, `helm`, `minikube`, `ansible`, `python3.11`, `git`) and exits `0` by default (use `--strict` to exit `1` on missing tools) so `make check` can run cleanly during early milestones before cluster tools are installed.

## M1: Foundation and CI

- **Pinned Python packages** (verified via PyPI JSON API): `fastapi==0.165.2`, `uvicorn==0.56.0`, `jinja2==3.1.6`, `httpx==0.29.0`, `pyarrow==26.0.1`, `pytest==9.2.0`, `ruff==0.17.6`.
- **Vendored Chart.js**: Downloaded `chart.umd.min.js` (`4.4.8`) from jsDelivr into `services/dashboard/src/static/chart.umd.min.js` so no external CDN is required at runtime.
- **Pinned Jenkins plugins** (verified via `plugins.jenkins.io` API): `workflow-aggregator:608.v67378e9d3db_1`, `git:5.11.0`, `github:1.48.0`, `github-branch-source:1988.v87ea_66346560`, `docker-workflow:653.v2f2c08eff0ec`, `hashicorp-vault-plugin:384.vda_86ec66c537`, `credentials-binding:728.v902a_273b_8947`, `configuration-as-code:2156.v7733a_d4c8366`, `job-dsl:3759.v91c1108cc4dd`, `timestamper:1.32`.
- **Jenkins host port**: Mapped `8081:8080` in `jenkins/docker-compose.jenkins.yml` so Jenkins does not collide with the local dashboard on port `8080`.
- **Jenkins network**: `jenkins/docker-compose.jenkins.yml` attaches to external network `minikube` per spec; `minikube start` must be run before bringing up Jenkins on the `minikube` network.
