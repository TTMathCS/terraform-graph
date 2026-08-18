terraform {
  required_version = ">= 1.5"
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "databases"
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

module "postgres" {
  source      = "../modules/sql/postgres"
  name        = "acme-prod-pg"
  region      = var.region
  env         = var.env
  network_id  = data.terraform_remote_state.network.outputs.network_id
  psa_depends = data.terraform_remote_state.network.outputs.psa_connection
  databases   = ["airflow", "appdb", "metastore"]
  tier        = "db-custom-8-32768"
}

output "pg_instance"    { value = module.postgres.instance_name }
output "pg_private_ip"  { value = module.postgres.private_ip }
output "pg_conn_secret" { value = module.postgres.conn_secret_id }
output "connection_name" { value = module.postgres.connection_name }
