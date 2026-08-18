variable "name"    { type = string }
variable "region"  { type = string }
variable "subnets" { type = map(string) }
variable "env"     { type = string }

module "labels" {
  source  = "../../common/labels"
  env     = var.env
  team    = "platform"
  service = "network"
}

resource "google_compute_network" "this" {
  name                    = var.name
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

module "subnet" {
  for_each   = var.subnets
  source     = "../subnet"
  name       = "${var.name}-${each.key}"
  network_id = google_compute_network.this.id
  cidr       = each.value
  region     = var.region
}

resource "google_compute_firewall" "internal" {
  name          = "${var.name}-allow-internal"
  network       = google_compute_network.this.name
  source_ranges = values(var.subnets)
  allow {
    protocol = "tcp"
    ports    = ["0-65535"]
  }
}

resource "google_compute_global_address" "psa" {
  name          = "${var.name}-psa"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 16
  network       = google_compute_network.this.id
}

resource "google_service_networking_connection" "psa" {
  network                 = google_compute_network.this.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.psa.name]
}

output "network_id"       { value = google_compute_network.this.id }
output "network_name"     { value = google_compute_network.this.name }
output "subnet_ids"       { value = { for k, m in module.subnet : k => m.subnet_id } }
output "psa_connection"   { value = google_service_networking_connection.psa.id }
output "labels"           { value = module.labels.labels }
