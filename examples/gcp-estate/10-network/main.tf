terraform {
  required_version = ">= 1.5"
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "network"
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
data "terraform_remote_state" "foundation" {
  backend = "gcs"
  config = {
    bucket = "acme-tfstate-prod"
    prefix = "foundation"
  }
}

module "vpc" {
  source = "../modules/network/vpc"
  name   = "acme-prod"
  region = var.region
  env    = var.env
  subnets = {
    app     = "10.10.0.0/20"
    data    = "10.20.0.0/20"
    compose = "10.30.0.0/20"
  }
}

resource "google_compute_firewall" "allow_health_checks" {
  name          = "allow-gcp-health-checks"
  network       = module.vpc.network_name
  source_ranges = ["35.191.0.0/16", "130.211.0.0/22"]
  allow {
    protocol = "tcp"
    ports    = ["8080"]
  }
}

output "network_id"     { value = module.vpc.network_id }
output "subnet_ids"     { value = module.vpc.subnet_ids }
output "psa_connection" { value = module.vpc.psa_connection }
