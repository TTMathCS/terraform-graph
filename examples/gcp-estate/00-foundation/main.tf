terraform {
  required_version = ">= 1.5"
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "foundation"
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

resource "google_project_service" "apis" {
  for_each = toset([
    "compute.googleapis.com",
    "sqladmin.googleapis.com",
    "dataproc.googleapis.com",
    "composer.googleapis.com",
    "secretmanager.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

resource "google_storage_bucket" "tfstate" {
  name                        = "acme-tfstate-prod"
  location                    = var.region
  versioning { enabled = true }
  uniform_bucket_level_access = true
}

resource "google_service_account" "terraform" {
  account_id   = "terraform-runner"
  display_name = "Terraform CI runner"
}

resource "google_project_iam_member" "terraform_editor" {
  project = var.project_id
  role    = "roles/editor"
  member  = "serviceAccount:${google_service_account.terraform.email}"
}

output "state_bucket"     { value = google_storage_bucket.tfstate.name }
output "terraform_sa"     { value = google_service_account.terraform.email }
output "enabled_services" { value = [for s in google_project_service.apis : s.service] }
