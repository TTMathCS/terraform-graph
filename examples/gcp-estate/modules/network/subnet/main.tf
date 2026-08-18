variable "name"          { type = string }
variable "network_id"    { type = string }
variable "cidr"          { type = string }
variable "region"        { type = string }
variable "secondary_pods" {
  type    = string
  default = ""
}

resource "google_compute_subnetwork" "this" {
  name                     = var.name
  ip_cidr_range            = var.cidr
  region                   = var.region
  network                  = var.network_id
  private_ip_google_access = true
}

resource "google_compute_router" "this" {
  name    = "${var.name}-router"
  region  = var.region
  network = var.network_id
}

resource "google_compute_router_nat" "this" {
  name                               = "${var.name}-nat"
  router                             = google_compute_router.this.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"
  subnetwork {
    name                    = google_compute_subnetwork.this.id
    source_ip_ranges_to_nat = ["ALL_IP_RANGES"]
  }
}

output "subnet_id"        { value = google_compute_subnetwork.this.id }
output "subnet_self_link" { value = google_compute_subnetwork.this.self_link }
