variable "env"     { type = string }
variable "team"    { type = string }
variable "service" { type = string }

locals {
  labels = {
    env        = var.env
    team       = var.team
    service    = var.service
    managed_by = "terraform"
  }
}

output "labels" { value = local.labels }
