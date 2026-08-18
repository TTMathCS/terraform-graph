#!/usr/bin/env bash
# MIG instance startup script.
set -euo pipefail
apt-get update && apt-get install -y docker.io
SECRET=$(gcloud secrets versions access latest --secret="acme-prod-pg-conn")
docker run -d -p 8080:8080 -e DB_HOST="$SECRET" gcr.io/acme-prod/api:latest
