"""Map provider resource types onto human-facing cloud services.

Ordering matters: Cloud Load Balancing and Compute Engine share the
``google_compute_`` prefix, so the specific patterns are tested first.
"""

from __future__ import annotations

import re

# (pattern, service, category) - first match wins.
_RULES: list[tuple[str, str, str]] = [
    # --- GCP: load balancing (must precede generic compute) --------------
    (r"^google_compute_(backend_service|region_backend_service|url_map|target_(http|https|tcp|ssl)_proxy|"
     r"global_forwarding_rule|forwarding_rule|health_check|(region_)?health_check|"
     r"managed_ssl_certificate|ssl_certificate|ssl_policy)$", "Cloud Load Balancing", "network"),
    # --- GCP: compute / VM ------------------------------------------------
    (r"^google_compute_(instance|instance_template|instance_from_template|"
     r"(region_)?instance_group_manager|instance_group|(region_)?autoscaler|disk|image|snapshot|"
     r"attached_disk|reservation)$", "Compute Engine", "compute"),
    # --- GCP: networking ---------------------------------------------------
    (r"^google_compute_(network|subnetwork|firewall|route|router|router_nat|router_interface|"
     r"address|global_address|vpn_.*|network_peering|network_endpoint_group)$", "VPC Network", "network"),
    (r"^google_service_networking_", "VPC Network", "network"),
    (r"^google_dns_", "Cloud DNS", "network"),
    # --- GCP: data ---------------------------------------------------------
    (r"^google_dataproc_", "Dataproc", "data"),
    (r"^google_composer_", "Cloud Composer", "data"),
    (r"^google_bigquery_", "BigQuery", "data"),
    (r"^google_dataflow_", "Dataflow", "data"),
    (r"^google_pubsub_", "Pub/Sub", "data"),
    (r"^google_bigtable_", "Bigtable", "data"),
    (r"^google_spanner_", "Spanner", "data"),
    (r"^google_(sql|alloydb)_", "Cloud SQL", "database"),
    (r"^google_(firestore|datastore)_", "Firestore", "database"),
    (r"^google_redis_", "Memorystore", "database"),
    # --- GCP: storage / platform ------------------------------------------
    (r"^google_storage_", "Cloud Storage", "storage"),
    (r"^google_filestore_", "Filestore", "storage"),
    (r"^google_container_", "GKE", "compute"),
    (r"^google_cloud_run", "Cloud Run", "compute"),
    (r"^google_cloudfunctions", "Cloud Functions", "compute"),
    (r"^google_secret_manager_", "Secret Manager", "security"),
    (r"^google_kms_", "Cloud KMS", "security"),
    (r"^google_(service_account|project_iam|organization_iam|folder_iam|iam_)", "IAM", "security"),
    (r"^google_project_service$", "Project APIs", "platform"),
    (r"^google_(project|folder|organization)", "Resource Manager", "platform"),
    (r"^google_monitoring_", "Cloud Monitoring", "observability"),
    (r"^google_logging_", "Cloud Logging", "observability"),
    (r"^google_artifact_registry", "Artifact Registry", "platform"),
    # --- other providers, coarse ------------------------------------------
    (r"^aws_", "AWS", "other"),
    (r"^azurerm_", "Azure", "other"),
    (r"^kubernetes_", "Kubernetes", "compute"),
    (r"^helm_", "Helm", "compute"),
    (r"^(random|null|time|local|external|archive|tls)_", "Utility", "utility"),
]

_COMPILED = [(re.compile(p), svc, cat) for p, svc, cat in _RULES]

# Category -> a stable colour slot the renderer maps to a palette entry.
CATEGORIES = [
    "compute", "network", "data", "database", "storage",
    "security", "platform", "observability", "utility", "other",
]


def classify(resource_type: str) -> tuple[str, str]:
    """Return ``(service, category)`` for a Terraform resource type."""
    for rx, svc, cat in _COMPILED:
        if rx.match(resource_type):
            return svc, cat
    if "_" in resource_type:
        provider = resource_type.split("_", 1)[0]
        return provider.title(), "other"
    return "Unknown", "other"
