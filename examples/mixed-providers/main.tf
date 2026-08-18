# A deliberately mixed estate: GCP alongside AWS, Kubernetes, Helm, Datadog
# and Cloudflare. Nothing here is GCP-specific to the scanner.
terraform {
  backend "gcs" {
    bucket = "mixed-tfstate"
    prefix = "mixed"
  }
}

provider "google" {
  project = "acme"
}
provider "aws" {
  region = "eu-west-1"
}

# --- GCP ---
resource "google_storage_bucket" "artifacts" {
  name     = "acme-artifacts"
  location = "EU"
}

resource "google_container_cluster" "primary" {
  name     = "acme-gke"
  location = "europe-west1"
}

# --- AWS, in the same project ---
resource "aws_s3_bucket" "backups" {
  bucket = "acme-backups"
}

resource "aws_iam_role" "replication" {
  name = "s3-replication"
}

resource "aws_s3_bucket_replication_configuration" "backups" {
  bucket = aws_s3_bucket.backups.id
  role   = aws_iam_role.replication.arn
}

resource "aws_rds_cluster" "reporting" {
  cluster_identifier = "acme-reporting"
  engine             = "aurora-postgresql"
}

# --- Kubernetes / Helm, wired to the GKE cluster ---
resource "kubernetes_namespace" "app" {
  metadata { name = "acme" }
}

resource "kubernetes_deployment" "api" {
  metadata {
    name      = "api"
    namespace = kubernetes_namespace.app.metadata[0].name
  }
}

resource "helm_release" "ingress" {
  name      = "ingress-nginx"
  chart     = "ingress-nginx"
  namespace = kubernetes_namespace.app.metadata[0].name
}

# --- SaaS providers ---
resource "datadog_monitor" "api_latency" {
  name    = "api latency"
  type    = "metric alert"
  query   = "avg(last_5m):avg:api.latency{*} > 500"
  message = "check ${kubernetes_deployment.api.metadata[0].name}"
}

module "cdn" {
  source        = "./modules/cdn"
  origin_bucket = google_storage_bucket.artifacts.name
  zone          = "acme.example"
}

output "gke_endpoint" { value = google_container_cluster.primary.endpoint }
