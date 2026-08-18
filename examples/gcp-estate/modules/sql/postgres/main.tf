variable "name"        { type = string }
variable "region"      { type = string }
variable "network_id"  { type = string }
variable "env"         { type = string }
variable "databases"   { type = list(string) }
variable "tier" {
  type    = string
  default = "db-custom-4-16384"
}
variable "psa_depends" { type = string }

module "labels" {
  source  = "../../common/labels"
  env     = var.env
  team    = "platform"
  service = "postgres"
}

resource "google_sql_database_instance" "this" {
  name             = var.name
  region           = var.region
  database_version = "POSTGRES_15"
  depends_on       = [var.psa_depends]

  settings {
    tier              = var.tier
    availability_type = "REGIONAL"
    user_labels       = module.labels.labels

    ip_configuration {
      ipv4_enabled    = false
      private_network = var.network_id
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }
  }
}

module "db" {
  for_each      = toset(var.databases)
  source        = "../database"
  instance_name = google_sql_database_instance.this.name
  db_name       = each.value
  owner         = "${each.value}_owner"
}

resource "google_secret_manager_secret" "conn" {
  secret_id = "${var.name}-conn"
  replication { auto {} }
}

resource "google_secret_manager_secret_version" "conn" {
  secret      = google_secret_manager_secret.conn.id
  secret_data = google_sql_database_instance.this.private_ip_address
}

output "instance_name"      { value = google_sql_database_instance.this.name }
output "connection_name"    { value = google_sql_database_instance.this.connection_name }
output "private_ip"         { value = google_sql_database_instance.this.private_ip_address }
output "conn_secret_id"     { value = google_secret_manager_secret.conn.secret_id }
