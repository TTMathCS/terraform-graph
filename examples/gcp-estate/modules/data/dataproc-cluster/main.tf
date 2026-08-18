variable "name"           { type = string }
variable "region"         { type = string }
variable "subnet_id"      { type = string }
variable "env"            { type = string }
variable "worker_count" {
  type    = number
  default = 4
}
variable "staging_prefix" { type = string }

module "labels" {
  source  = "../../common/labels"
  env     = var.env
  team    = "data"
  service = "dataproc"
}

module "staging_bucket" {
  source        = "../gcs-bucket"
  name          = "${var.staging_prefix}-dataproc-staging"
  location      = var.region
  labels        = module.labels.labels
  lifecycle_age = 30
}

module "init_actions_bucket" {
  source   = "../gcs-bucket"
  name     = "${var.staging_prefix}-dataproc-init"
  location = var.region
  labels   = module.labels.labels
}

resource "google_service_account" "dataproc" {
  account_id   = "${var.name}-sa"
  display_name = "Dataproc ${var.name}"
}

resource "google_storage_bucket_object" "init_script" {
  name   = "init-actions/install-deps.sh"
  bucket = module.init_actions_bucket.bucket_name
  source = "${path.module}/../../../scripts/dataproc_init_action.sh"
}

resource "google_dataproc_cluster" "this" {
  name   = var.name
  region = var.region
  labels = module.labels.labels

  cluster_config {
    staging_bucket = module.staging_bucket.bucket_name

    gce_cluster_config {
      subnetwork      = var.subnet_id
      service_account = google_service_account.dataproc.email
      internal_ip_only = true
    }

    master_config {
      num_instances = 1
      machine_type  = "n2-standard-4"
    }

    worker_config {
      num_instances = var.worker_count
      machine_type  = "n2-standard-8"
    }

    initialization_action {
      script      = "gs://${module.init_actions_bucket.bucket_name}/${google_storage_bucket_object.init_script.name}"
      timeout_sec = 500
    }
  }
}

output "cluster_name"   { value = google_dataproc_cluster.this.name }
output "staging_bucket" { value = module.staging_bucket.bucket_name }
output "service_account" { value = google_service_account.dataproc.email }
