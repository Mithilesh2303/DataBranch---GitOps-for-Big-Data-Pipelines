# Human Steps

These steps require accounts, local cluster setup, or UI actions that cannot be automated by the coding agent.

1. **Host prerequisites**: Ensure `docker`, `docker compose`, `kubectl`, `helm`, `minikube`, `ansible`, `python3.11`, and `git` are installed (run `./scripts/check_prereqs.sh --strict` to verify).
2. **GitHub & Docker Hub**: Create the GitHub repository, push the code, and create a Docker Hub account and access token (`repo` / read-write scope) for `<DOCKERHUB_USER>/databranch-<service>`.
3. **Minikube**: Start Minikube with ~6 CPUs and 10–12 GB RAM using the Docker driver, and enable the storage provisioner:
   ```bash
   minikube start --driver=docker --cpus=6 --memory=10240
   minikube addons enable default-storageclass
   minikube addons enable storage-provisioner
   ```
4. **Local secrets**: Copy `ansible/secrets.local.yml.example` to `ansible/secrets.local.yml` and fill in your Docker Hub username/token, MinIO keys, and lakeFS keys.
5. **Webhook exposure**: Expose local Jenkins with `ngrok` or `smee.io`, then add a GitHub webhook pointing to `<public-jenkins-url>/github-webhook/` for push and pull request events.
6. **Dataset**: Run `scripts/download_data.sh` and `scripts/upload_dataset.sh` after confirming the NYC TLC trip record license and file list.
7. **Kibana dashboard**: After M2 and M3, build the Kibana dashboard in the UI and export it to `observability/kibana/dashboards.ndjson`.
8. **Demo rehearsal**: Rehearse `docs/demo-script.md`.
