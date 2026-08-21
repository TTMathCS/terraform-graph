"""Map any provider's resource types onto human-facing services.

Three tiers, tried in order:

1. **Named rules** for providers worth naming precisely. GCP is the most
   detailed because that is what this was built against, but AWS and Azure
   are covered too.
2. **Keyword inference** for everything else, so a provider nobody
   anticipated still lands in a sensible category and colour rather than a
   grey "other" bucket.
3. **Provider name** as the service label, prettified.

Nothing is ever dropped: an unrecognised resource still becomes a node with
all of its dependencies. Classification only affects the label, the colour and
the category filter.
"""

from __future__ import annotations

import re

# Ordering matters within a provider: load balancing and compute share the
# google_compute_ and aws_ prefixes, so the specific patterns come first.
_RULES: list[tuple[str, str, str]] = [
    # ---------------- Google Cloud ----------------------------------------
    ((r"^google_compute_(backend_service|region_backend_service|url_map|target_(http|https|tcp|ssl)_proxy|"
      r"global_forwarding_rule|forwarding_rule|(region_)?health_check|"
      r"managed_ssl_certificate|ssl_certificate|ssl_policy)$"), "Cloud Load Balancing", "network"),
    ((r"^google_compute_(instance|instance_template|instance_from_template|"
      r"(region_)?instance_group_manager|instance_group|(region_)?autoscaler|disk|image|snapshot|"
      r"attached_disk|reservation)$"), "Compute Engine", "compute"),
    ((r"^google_compute_(network|subnetwork|firewall|route|router|router_nat|router_interface|"
      r"address|global_address|vpn_.*|network_peering|network_endpoint_group)$"), "VPC Network", "network"),
    (r"^google_service_networking_", "VPC Network", "network"),
    (r"^google_dns_", "Cloud DNS", "network"),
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

    # ---------------- AWS --------------------------------------------------
    ((r"^aws_(lb|alb|elb|lb_listener|lb_target_group|alb_target_group|lb_listener_rule|"
      r"api_gateway|apigatewayv2)"), "Elastic Load Balancing", "network"),
    ((r"^aws_(instance|launch_template|launch_configuration|autoscaling_|ami|ebs_|spot_|"
      r"placement_group|key_pair)"), "EC2", "compute"),
    (r"^aws_(lambda_)", "Lambda", "compute"),
    (r"^aws_(ecs_|ecr_|eks_|batch_|apprunner_)", "Containers", "compute"),
    ((r"^aws_(vpc|subnet|security_group|route|internet_gateway|nat_gateway|eip|"
      r"network_acl|network_interface|vpn_|customer_gateway|egress_only|default_vpc)"), "VPC", "network"),
    (r"^aws_route53", "Route 53", "network"),
    (r"^aws_cloudfront", "CloudFront", "network"),
    (r"^aws_(rds_|db_|aurora|dynamodb_|elasticache_|redshift_|neptune_|docdb_|memorydb_|timestream)",
     "Databases", "database"),
    (r"^aws_(s3_|efs_|fsx_|backup_|glacier)", "Storage", "storage"),
    (r"^aws_(glue_|emr_|athena_|kinesis|msk_|quicksight|lakeformation|datapipeline)", "Analytics", "data"),
    (r"^aws_(sqs_|sns_|eventbridge|cloudwatch_event|mq_|step_functions|sfn_)", "Messaging", "data"),
    ((r"^aws_(iam_|kms_|secretsmanager_|acm_|wafv?_|shield_|guardduty_|securityhub_|"
      r"cognito_|organizations_)"), "IAM & Security", "security"),
    (r"^aws_(cloudwatch|xray_|cloudtrail)", "CloudWatch", "observability"),

    # ---------------- Azure ------------------------------------------------
    (r"^azurerm_(lb|application_gateway|traffic_manager|front_door)", "Load Balancing", "network"),
    ((r"^azurerm_(linux_virtual_machine|windows_virtual_machine|virtual_machine|"
      r"managed_disk|availability_set|image|shared_image)"), "Virtual Machines", "compute"),
    (r"^azurerm_(kubernetes_|container_)", "Containers", "compute"),
    (r"^azurerm_(function_app|app_service|linux_web_app|windows_web_app|service_plan)",
     "App Service", "compute"),
    ((r"^azurerm_(virtual_network|subnet|network_security|network_interface|public_ip|"
      r"route_table|nat_gateway|private_endpoint|private_dns|dns_)"), "Virtual Network", "network"),
    (r"^azurerm_(storage_)", "Storage", "storage"),
    (r"^azurerm_(mssql_|sql_|postgresql_|mysql_|mariadb_|cosmosdb_|redis_)", "Databases", "database"),
    (r"^azurerm_(eventhub|servicebus|databricks|synapse|data_factory|stream_analytics)",
     "Data Platform", "data"),
    (r"^azurerm_(key_vault|role_|user_assigned_identity|policy_)", "Identity & Key Vault", "security"),
    (r"^azurerm_(monitor_|log_analytics|application_insights)", "Monitor", "observability"),
    (r"^azurerm_(resource_group|subscription|management_group)", "Resource Manager", "platform"),
    (r"^azuread_", "Entra ID", "security"),

    # ---------------- other common providers --------------------------------
    (r"^kubernetes_", "Kubernetes", "compute"),
    (r"^helm_", "Helm", "compute"),
    (r"^(random|null|time|local|external|archive|tls|template)_", "Utility", "utility"),
]

_COMPILED = [(re.compile(p), svc, cat) for p, svc, cat in _RULES]

# Tier 2: infer a category from words in the type name, for providers with no
# explicit rules. Order matters - "database" before the looser "instance".
_KEYWORDS: list[tuple[str, str]] = [
    (r"bucket|blob|storage|volume|filesystem|disk|archive|backup", "storage"),
    (r"database|db_|_db$|sql|postgres|mysql|mongo|redis|cassandra|table|schema|warehouse",
     "database"),
    (r"topic|queue|stream|kafka|pubsub|event|pipeline|dataset|job|cluster|etl|dag|airflow",
     "data"),
    (r"vpc|subnet|network|firewall|dns|route|gateway|load_?balancer|_lb$|ingress|cdn|domain|record",
     "network"),
    # Before security: a bare "policy" is far too greedy - alert_policy,
    # cache_policy and scaling_policy are not security objects.
    (r"monitor|alert|log_|_log|logging|metric|trace|dashboard|apm|slo|incident|oncall",
     "observability"),
    ((r"iam|role|permission|secret|key_?vault|kms|cert|credential|token|auth|sso|oauth|"
      r"policy_document|iam_policy|acl|firewall_policy"), "security"),
    (r"instance|vm$|virtual_machine|server|node|container|pod|deployment|function|app|service|worker",
     "compute"),
    (r"project|organization|folder|subscription|account|workspace|registry|repository", "platform"),
]
_KEYWORDS_C = [(re.compile(p), c) for p, c in _KEYWORDS]

# Tier 3: prettify provider prefixes that Title Case would mangle.
_PROVIDER_NAMES = {
    "aws": "AWS", "azurerm": "Azure", "azuread": "Entra ID", "google": "Google Cloud",
    "google-beta": "Google Cloud", "k8s": "Kubernetes", "gitlab": "GitLab",
    "github": "GitHub", "mongodbatlas": "MongoDB Atlas", "postgresql": "PostgreSQL",
    "mysql": "MySQL", "opensearch": "OpenSearch", "pagerduty": "PagerDuty",
    "newrelic": "New Relic", "datadog": "Datadog", "cloudflare": "Cloudflare",
    "snowflake": "Snowflake", "databricks": "Databricks", "confluent": "Confluent",
    "okta": "Okta", "vault": "Vault", "consul": "Consul", "nomad": "Nomad",
    "kubectl": "Kubernetes", "docker": "Docker", "tfe": "Terraform Cloud",
}

CATEGORIES = [
    "compute", "network", "data", "database", "storage",
    "security", "platform", "observability", "utility", "other",
]


def provider_of(resource_type: str) -> str:
    """The provider prefix of a resource type (``aws_s3_bucket`` -> ``aws``)."""
    return resource_type.split("_", 1)[0] if "_" in resource_type else resource_type


def classify(resource_type: str) -> tuple[str, str]:
    """Return ``(service, category)`` for any Terraform resource type."""
    for rx, svc, cat in _COMPILED:
        if rx.match(resource_type):
            return svc, cat

    prov = provider_of(resource_type)
    label = _PROVIDER_NAMES.get(prov, prov.replace("-", " ").title())

    rest = resource_type[len(prov) + 1:] if "_" in resource_type else resource_type
    for rx, cat in _KEYWORDS_C:
        if rx.search(rest):
            return label, cat
    return label, "other"
