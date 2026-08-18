variable "instance_name" { type = string }
variable "db_name"       { type = string }
variable "owner"         { type = string }

resource "google_sql_database" "this" {
  name     = var.db_name
  instance = var.instance_name
}

resource "google_sql_user" "owner" {
  name     = var.owner
  instance = var.instance_name
  password = random_password.owner.result
}

resource "random_password" "owner" {
  length  = 32
  special = true
}

output "database_name" { value = google_sql_database.this.name }
