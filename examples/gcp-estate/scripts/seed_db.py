#!/usr/bin/env python3
"""Apply schema migrations to the Cloud SQL postgres instance."""
import os
import psycopg2

INSTANCE = os.environ.get("PG_INSTANCE", "acme-prod-pg")
DATABASES = ["airflow", "appdb", "metastore"]

def main():
    for db in DATABASES:
        conn = psycopg2.connect(host=os.environ["PG_HOST"], dbname=db)
        conn.close()

if __name__ == "__main__":
    main()
