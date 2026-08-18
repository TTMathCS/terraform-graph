variable "name"           { type = string }
variable "instance_group" { type = string }
variable "health_check_id" { type = string }

resource "google_compute_backend_service" "this" {
  name          = var.name
  protocol      = "HTTP"
  port_name     = "http"
  health_checks = [var.health_check_id]
  timeout_sec   = 30

  backend {
    group           = var.instance_group
    balancing_mode  = "UTILIZATION"
    capacity_scaler = 1.0
  }

  log_config {
    enable      = true
    sample_rate = 1.0
  }
}

output "backend_service_id" { value = google_compute_backend_service.this.id }
