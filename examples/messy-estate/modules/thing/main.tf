variable "needed" {
  type = string
}

variable "optional" {
  type    = string
  default = "ok"
}

resource "google_storage_bucket" "b" {
  name = var.needed
}

output "name" {
  value = google_storage_bucket.b.name
}

provider "google" {          # TF113: reusable modules should inherit providers
  project = "hardcoded"
}
