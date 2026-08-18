terraform {
  required_version = ">= 1.5"
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "data-platform"
  }
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
data "terraform_remote_state" "network" {
  backend = "gcs"
  config = {
    bucket = "acme-tfstate-prod"
    prefix = "network"
  }
}
data "terraform_remote_state" "databases" {
  backend = "gcs"
  config = {
    bucket = "acme-tfstate-prod"
    prefix = "databases"
  }
}

module "dataproc" {
  source         = "../modules/data/dataproc-cluster"
  name           = "acme-analytics"
  region         = var.region
  env            = var.env
  subnet_id      = data.terraform_remote_state.network.outputs.subnet_ids["data"]
  staging_prefix = "acme-prod"
  worker_count   = 8
}

module "curated_bucket" {
  source   = "../modules/data/gcs-bucket"
  name     = "acme-prod-curated"
  location = var.region
}

resource "google_bigquery_dataset" "warehouse" {
  dataset_id = "warehouse"
  location   = "EU"
}

resource "google_bigquery_table" "events" {
  dataset_id = google_bigquery_dataset.warehouse.dataset_id
  table_id   = "events"
}

# dataproc metastore lives in the shared postgres
resource "google_secret_manager_secret_iam_member" "metastore" {
  secret_id = data.terraform_remote_state.databases.outputs.pg_conn_secret
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.dataproc.service_account}"
}

output "cluster_name"   { value = module.dataproc.cluster_name }
output "curated_bucket" { value = module.curated_bucket.bucket_name }
output "warehouse_id"   { value = google_bigquery_dataset.warehouse.dataset_id }
