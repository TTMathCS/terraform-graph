#!/usr/bin/env bash
# Creates the GCS state bucket before 00-foundation can run.
set -euo pipefail
PROJECT="${1:-acme-prod}"
REGION="${2:-europe-west1}"
gcloud storage buckets create "gs://acme-tfstate-prod" \
  --project="$PROJECT" --location="$REGION" --uniform-bucket-level-access
gcloud storage buckets update "gs://acme-tfstate-prod" --versioning
