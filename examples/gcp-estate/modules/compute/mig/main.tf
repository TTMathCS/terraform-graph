variable "name"       { type = string }
variable "region"     { type = string }
variable "subnet_id"  { type = string }
variable "env"        { type = string }
variable "min_size" {
  type    = number
  default = 2
}
variable "max_size" {
  type    = number
  default = 10
}
variable "startup_script_path" { type = string }

module "labels" {
  source  = "../../common/labels"
  env     = var.env
  team    = "app"
  service = "serving"
}

module "template" {
  source              = "../instance-template"
  name                = var.name
  subnet_id           = var.subnet_id
  labels              = module.labels.labels
  startup_script_path = var.startup_script_path
}

resource "google_compute_health_check" "this" {
  name = "${var.name}-hc"
  http_health_check {
    port         = 8080
    request_path = "/healthz"
  }
}

resource "google_compute_region_instance_group_manager" "this" {
  name               = "${var.name}-mig"
  region             = var.region
  base_instance_name = var.name

  version {
    instance_template = module.template.template_id
  }

  named_port {
    name = "http"
    port = 8080
  }

  auto_healing_policies {
    health_check      = google_compute_health_check.this.id
    initial_delay_sec = 120
  }
}

resource "google_compute_region_autoscaler" "this" {
  name   = "${var.name}-autoscaler"
  region = var.region
  target = google_compute_region_instance_group_manager.this.id

  autoscaling_policy {
    min_replicas = var.min_size
    max_replicas = var.max_size
    cpu_utilization { target = 0.6 }
  }
}

output "instance_group" { value = google_compute_region_instance_group_manager.this.instance_group }
output "health_check_id" { value = google_compute_health_check.this.id }
output "service_account" { value = module.template.service_account }
