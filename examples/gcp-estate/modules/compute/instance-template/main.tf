variable "name"         { type = string }
variable "subnet_id"    { type = string }
variable "machine_type" {
  type    = string
  default = "n2-standard-2"
}
variable "labels"       { type = map(string) }
variable "startup_script_path" { type = string }

resource "google_service_account" "vm" {
  account_id   = "${var.name}-vm"
  display_name = "VM SA for ${var.name}"
}

resource "google_compute_instance_template" "this" {
  name_prefix  = "${var.name}-"
  machine_type = var.machine_type
  labels       = var.labels

  disk {
    source_image = "debian-cloud/debian-12"
    auto_delete  = true
    boot         = true
  }

  network_interface {
    subnetwork = var.subnet_id
  }

  service_account {
    email  = google_service_account.vm.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    startup-script = file(var.startup_script_path)
  }

  lifecycle { create_before_destroy = true }
}

output "template_id"    { value = google_compute_instance_template.this.id }
output "service_account" { value = google_service_account.vm.email }
