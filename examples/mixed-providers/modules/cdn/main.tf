variable "origin_bucket" { type = string }
variable "zone" { type = string }

resource "cloudflare_record" "cdn" {
  zone_id = var.zone
  name    = "cdn"
  type    = "CNAME"
  value   = "${var.origin_bucket}.storage.googleapis.com"
}

resource "cloudflare_page_rule" "cache" {
  zone_id = var.zone
  target  = "cdn.${var.zone}/*"
  actions { cache_level = "cache_everything" }
}

output "cdn_host" { value = cloudflare_record.cdn.name }
