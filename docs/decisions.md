# Architecture & Implementation Decisions

This file records every non-obvious choice, pinned version rationale, and any fallback used from `DATABRANCH_AGENT_SPEC.md`.

## M0: Scaffolding

- **Local Python virtual environment (`.venv`)**: Created using host `python3` (Python 3.14.5) with `ruff==0.17.6` and `pytest==9.2.0` installed locally for `make lint` and `make test`. Container images will still pin `python:3.11-slim` as required by the spec.
- **`scripts/check_prereqs.sh` default mode**: Prints `[OK]` / `[MISSING]` for all 8 required tools (`docker`, `docker compose`, `kubectl`, `helm`, `minikube`, `ansible`, `python3.11`, `git`) and exits `0` by default (use `--strict` to exit `1` on missing tools) so `make check` can run cleanly during early milestones before cluster tools are installed.
