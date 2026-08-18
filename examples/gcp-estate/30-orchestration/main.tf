terraform {
  required_version = ">= 1.5"
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "orchestration"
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
data "terraform_remote_state" "data-platform" {
  backend = "gcs"
  config = {
    bucket = "acme-tfstate-prod"
    prefix = "data-platform"
  }
}

resource "google_service_account" "composer" {
  account_id   = "composer-runner"
  display_name = "Cloud Composer"
}

resource "google_composer_environment" "main" {
  name   = "acme-orchestrator"
  region = var.region

  config {
    software_config {
      image_version = "composer-2-airflow-2"
      env_variables = {
        DATAPROC_CLUSTER = module.dataproc_ref.cluster_name
        CURATED_BUCKET   = data.terraform_remote_state.data-platform.outputs.curated_bucket
        PG_INSTANCE      = data.terraform_remote_state.databases.outputs.connection_name
      }
    }

    node_config {
      network         = data.terraform_remote_state.network.outputs.network_id
      subnetwork      = data.terraform_remote_state.network.outputs.subnet_ids["compose"]
      service_account = google_service_account.composer.email
    }
  }
}

module "dataproc_ref" {
  source         = "../modules/data/dataproc-cluster"
  name           = "acme-adhoc"
  region         = var.region
  env            = var.env
  subnet_id      = data.terraform_remote_state.network.outputs.subnet_ids["data"]
  staging_prefix = "acme-prod-adhoc"
  worker_count   = 2
}

module "dag_bucket" {
  source   = "../modules/data/gcs-bucket"
  name     = "acme-prod-dags"
  location = var.region
}

resource "google_project_iam_member" "composer_dataproc" {
  project = var.project_id
  role    = "roles/dataproc.editor"
  member  = "serviceAccount:${google_service_account.composer.email}"
}

output "airflow_uri" { value = google_composer_environment.main.config[0].airflow_uri }
output "dag_bucket"  { value = module.dag_bucket.bucket_name }
