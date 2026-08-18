#!/usr/bin/env bash
# Init a single project against the shared GCS backend.
set -euo pipefail
PROJECT_DIR="$1"
cd "$PROJECT_DIR"
terraform init -backend-config="bucket=acme-tfstate-prod" -reconfigure
terraform validate
