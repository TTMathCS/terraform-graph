variable "name"          { type = string }
variable "location"      { type = string }
variable "labels" {
  type    = map(string)
  default = {}
}
variable "lifecycle_age" {
  type    = number
  default = 90
}

resource "google_storage_bucket" "this" {
  name                        = var.name
  location                    = var.location
  uniform_bucket_level_access = true
  labels                      = var.labels

  lifecycle_rule {
    condition { age = var.lifecycle_age }
    action    { type = "Delete" }
  }
}

output "bucket_name" { value = google_storage_bucket.this.name }
output "bucket_url"  { value = google_storage_bucket.this.url }
