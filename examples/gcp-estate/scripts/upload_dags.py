#!/usr/bin/env python3
"""Sync Airflow DAGs into the Composer DAG bucket."""
import subprocess, sys

DAG_BUCKET = "acme-prod-dags"
DATAPROC_CLUSTER = "acme-analytics"

def main(src: str = "dags/") -> int:
    return subprocess.call(
        ["gsutil", "-m", "rsync", "-r", "-d", src, f"gs://{DAG_BUCKET}/dags"]
    )

if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
