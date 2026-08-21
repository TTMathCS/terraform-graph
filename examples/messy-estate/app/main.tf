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
  # Fake. A placeholder so TF106 fires and the redactor has a target.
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

# --- best-practice violations, all intentional -----------------------------

variable "untyped" {              # TF300: no type
  description = "anything goes"
}

variable "loose" {                # TF301: typed any
  description = "no shape at all"
  type        = any
}

variable "db_password" {          # TF302: secret input, not sensitive
  description = "the database password"
  type        = string
}

output "admin_password" {         # TF303: secret output, not sensitive
  description = "leaks into plan output"
  value       = google_sql_user.admin.password
}

resource "google_storage_bucket" "google_storage_bucket" {   # TF309
  name          = "named-after-its-own-type"
  location      = "EU"
  force_destroy = true                                       # TF110
}

resource "google_sql_database_instance" "no_guard" {
  name                = "unguarded"
  database_version    = "POSTGRES_15"
  deletion_protection = false                                # TF111
}

resource "google_storage_bucket_iam_member" "public" {       # TF112
  bucket = "named-after-its-own-type"
  role   = "roles/storage.objectViewer"
  member = "allUsers"
}

resource "google_compute_instance" "counted" {
  count        = length(var.zones)                           # TF307
  name         = "vm-${count.index}"
  machine_type = "e2-small"
  zone         = element(var.zones, count.index)
}

variable "zones" {
  description = "zones to spread across"
  type        = list(string)
}
