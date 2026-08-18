variable "name"            { type = string }
variable "instance_group"  { type = string }
variable "health_check_id" { type = string }
variable "domain"          { type = string }

module "backend" {
  source          = "../backend-service"
  name            = "${var.name}-backend"
  instance_group  = var.instance_group
  health_check_id = var.health_check_id
}

resource "google_compute_managed_ssl_certificate" "this" {
  name = "${var.name}-cert"
  managed { domains = [var.domain] }
}

resource "google_compute_url_map" "this" {
  name            = "${var.name}-urlmap"
  default_service = module.backend.backend_service_id
}

resource "google_compute_target_https_proxy" "this" {
  name             = "${var.name}-proxy"
  url_map          = google_compute_url_map.this.id
  ssl_certificates = [google_compute_managed_ssl_certificate.this.id]
}

resource "google_compute_global_address" "lb" {
  name = "${var.name}-ip"
}

resource "google_compute_global_forwarding_rule" "this" {
  name       = "${var.name}-fr"
  target     = google_compute_target_https_proxy.this.id
  ip_address = google_compute_global_address.lb.address
  port_range = "443"
}

output "lb_ip"      { value = google_compute_global_address.lb.address }
output "url_map_id" { value = google_compute_url_map.this.id }
