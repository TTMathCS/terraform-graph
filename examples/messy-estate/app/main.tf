# No backend block -> local state (TF102).
# No required_version (TF104).
terraform {
  required_providers {
    google = {
      source = "hashicorp/google"     # no version constraint (TF103)
    }
  }
}

provider "google" {}

variable "region" {
  type    = string
  default = "europe-west1"
}

variable "never_used" {              # TF100
  type = string
}

locals {
  unused_local = "nothing reads this"   # TF101
}

resource "google_storage_bucket" "orphan" {   # TF107: no edges either way
  name     = "orphan-bucket"
  location = var.region
}

resource "google_sql_user" "admin" {          # TF106: hardcoded credential
  name     = "admin"
  password = "hunter2-in-plaintext"
  instance = "some-instance"
}

resource "google_compute_firewall" "wide_open" {   # TF108
  name          = "allow-all"
  network       = "default"
  source_ranges = ["0.0.0.0/0"]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

resource "google_storage_bucket" "uses_ghost" {
  name     = "x"
  location = var.undeclared_region      # TF001
  labels   = { t = local.ghost }        # TF002
}

module "thing" {
  source = "./../modules/thing"
  # required variable "needed" is not passed        -> TF003
  bogus_argument = "not declared by the child"      #  TF004
}

module "gone" {
  source = "./does-not-exist"           # TF005
}

module "remote" {
  source = "git::https://example.com/mod.git"   # TF105: unpinned
}

resource "null_resource" "runner" {
  provisioner "local-exec" {
    command = "bash ${path.module}/../scripts/missing.sh"   # TF008
  }
}
