terraform {
  required_version = ">= 1.5"
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "app-serving"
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

module "mig" {
  source              = "../modules/compute/mig"
  name                = "acme-api"
  region              = var.region
  env                 = var.env
  subnet_id           = data.terraform_remote_state.network.outputs.subnet_ids["app"]
  min_size            = 3
  max_size            = 20
  startup_script_path = "${path.module}/../scripts/vm_startup.sh"
}

module "lb" {
  source          = "../modules/lb/https-lb"
  name            = "acme-api"
  domain          = "api.acme.example"
  instance_group  = module.mig.instance_group
  health_check_id = module.mig.health_check_id
}

resource "google_secret_manager_secret_iam_member" "api_db" {
  secret_id = data.terraform_remote_state.databases.outputs.pg_conn_secret
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.mig.service_account}"
}

resource "google_dns_record_set" "api" {
  name         = "api.acme.example."
  type         = "A"
  ttl          = 300
  managed_zone = "acme-example"
  rrdatas      = [module.lb.lb_ip]
}

output "lb_ip"  { value = module.lb.lb_ip }
output "api_dns" { value = google_dns_record_set.api.name }
