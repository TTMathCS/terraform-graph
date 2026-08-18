#!/usr/bin/env bash
# Dataproc initialization action - installs python deps on every node.
set -euo pipefail
pip install --upgrade pyarrow google-cloud-storage psycopg2-binary
gsutil cp gs://acme-prod-dataproc-init/conf/spark-defaults.conf /etc/spark/conf/
