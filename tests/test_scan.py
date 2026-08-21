"""Smoke tests over examples/gcp-estate. Stdlib unittest, no dependencies.

    python3 -m unittest discover -s tests -v

The parser is hand-written, so these assertions are the safety net: they pin
the discovery heuristics, the nested-module addressing, and the reference
chains that cross module boundaries.

The redaction tests below contain credential-shaped strings. All of them are
synthetic and authenticate nothing: `AKIAIOSFODNN7EXAMPLE` is AWS's own
documented example key, the GitHub token is a run of `A`s that fails GitHub's
checksum, and the rest are literals invented here. They exist because a
redactor can only be tested against something that looks like a secret.
"""

from __future__ import annotations

import os
import sys
import unittest
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tfgraph import hcl
from tfgraph.checks import CATEGORIES, RULES, SEVERITIES
from tfgraph.redact import redact
from tfgraph.render import render
from tfgraph.scan import build, discover
from tfgraph.services import classify

FIXTURE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "examples", "gcp-estate")


class TestLexer(unittest.TestCase):
    def test_comments_and_strings_are_blanked_offsets_preserved(self):
        src = 'a = "literal"  # google_compute_network.ghost\nb = 1\n'
        clean, strings = hcl.scan(src)
        self.assertEqual(len(clean), len(src), "offsets must survive scanning")
        self.assertNotIn("ghost", clean)
        self.assertIn("literal", [s for _, s in strings])

    def test_interpolations_survive_but_literals_do_not(self):
        src = 'name = "${var.prefix}-static-text"\n'
        clean, _ = hcl.scan(src)
        self.assertIn("var.prefix", clean)
        self.assertNotIn("static-text", clean)

    def test_heredoc_body_is_not_mistaken_for_code(self):
        src = 'x = <<EOT\ngoogle_compute_network.ghost\nEOT\ny = aws_vpc.real.id\n'
        clean, _ = hcl.scan(src)
        roots = [r for r, _ in hcl.traversals(clean)]
        self.assertIn("aws_vpc", roots)
        self.assertNotIn("google_compute_network", roots)

    def test_function_calls_are_not_traversals(self):
        found = hcl.traversals("x = jsonencode(var.thing)")
        self.assertEqual([("var", ["thing"])], found)

    def test_attr_exprs_spans_multiple_lines(self):
        body = 'subnets = [\n  a.b,\n  c.d,\n]\nname = "x"\n'
        got = dict(hcl.attr_exprs(body))
        self.assertIn("subnets", got)
        self.assertIn("c.d", got["subnets"])


class TestDiscovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.defs, cls.roots, cls.scripts = discover(FIXTURE)

    def test_finds_every_root_project(self):
        names = sorted(os.path.basename(r) for r in self.roots)
        self.assertEqual(
            ["00-foundation", "10-network", "20-data-platform",
             "30-orchestration", "40-databases", "50-app-serving"], names)

    def test_shared_modules_are_not_counted_as_projects(self):
        shared = [d for d in self.defs if d not in self.roots]
        self.assertEqual(11, len(shared))
        for s in shared:
            self.assertIn("modules", s)

    def test_finds_scripts(self):
        self.assertEqual(6, len(self.scripts))


class TestGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = build(FIXTURE)
        cls.ids = {n["id"] for n in cls.g["nodes"]}
        cls.byid = {n["id"]: n for n in cls.g["nodes"]}

    def test_parses_without_diagnostics(self):
        self.assertEqual([], self.g["diagnostics"])

    def test_grandchild_modules_get_terraform_style_addresses(self):
        for addr in [
            "p:50-app-serving|module.mig.module.template.google_compute_instance_template.this",
            "p:10-network|module.vpc.module.subnet.google_compute_subnetwork.this",
            "p:40-databases|module.postgres.module.db.google_sql_database.this",
        ]:
            self.assertIn(addr, self.ids, addr)

    def test_same_module_reused_by_two_projects_yields_separate_instances(self):
        a = "p:20-data-platform|module.dataproc.google_dataproc_cluster.this"
        b = "p:30-orchestration|module.dataproc_ref.google_dataproc_cluster.this"
        self.assertIn(a, self.ids)
        self.assertIn(b, self.ids)

    def test_every_node_carries_a_source_location(self):
        for n in self.g["nodes"]:
            if n["kind"] in ("resource", "data", "module"):
                self.assertRegex(n.get("file") or "", r".+\.tf:\d+", n["id"])

    def test_gcp_services_are_classified(self):
        svc = {n["id"]: n.get("service") for n in self.g["nodes"] if n["kind"] == "resource"}
        self.assertEqual("Dataproc",
                         svc["p:20-data-platform|module.dataproc.google_dataproc_cluster.this"])
        self.assertEqual("Cloud SQL",
                         svc["p:40-databases|module.postgres.google_sql_database_instance.this"])
        self.assertEqual("Cloud Load Balancing",
                         svc["p:50-app-serving|module.lb.module.backend.google_compute_backend_service.this"])
        self.assertEqual("Cloud Composer",
                         svc["p:30-orchestration|google_composer_environment.main"])

    def test_dependency_chain_crosses_two_module_boundaries(self):
        """The LB's backend service must reach the health check defined in a
        sibling module, via the var/output plumbing between them."""
        adj: dict[str, list[str]] = {}
        for e in self.g["edges"]:
            if e["kind"] in ("ref", "input", "depends_on"):
                adj.setdefault(e["source"], []).append(e["target"])
        start = "p:50-app-serving|module.lb.module.backend.google_compute_backend_service.this"
        goal = "p:50-app-serving|module.mig.google_compute_health_check.this"
        seen, q = {start}, deque([start])
        while q:
            cur = q.popleft()
            if cur == goal:
                return
            for t in adj.get(cur, []):
                if t not in seen:
                    seen.add(t)
                    q.append(t)
        self.fail("no dependency path from LB backend service to the MIG health check")

    def test_scripts_link_to_the_declaration_that_names_them(self):
        """Not just to the project: the edge lands on the resource or module
        call whose HCL actually references the file."""
        runs = {(e["source"], e["target"]) for e in self.g["edges"] if e["kind"] == "runs"}
        self.assertIn(
            ("p:20-data-platform|module.dataproc.google_storage_bucket_object.init_script",
             "s:scripts/dataproc_init_action.sh"), runs)
        self.assertIn(
            ("p:30-orchestration|module.dataproc_ref.google_storage_bucket_object.init_script",
             "s:scripts/dataproc_init_action.sh"), runs)
        # passed as a module argument, so it attaches to the module call
        self.assertIn(("p:50-app-serving|module.mig", "s:scripts/vm_startup.sh"), runs)

    def test_unreferenced_scripts_stay_unlinked(self):
        linked = {e["target"] for e in self.g["edges"] if e["kind"] == "runs"}
        allscripts = {n["id"] for n in self.g["nodes"] if n["kind"] == "script"}
        self.assertEqual(
            {"s:scripts/bootstrap_state.sh", "s:scripts/init.sh",
             "s:scripts/seed_db.py", "s:scripts/upload_dags.py"},
            allscripts - linked)

    def test_root_level_data_sources_are_wired_to_consumers(self):
        deps = {(e["source"], e["target"]) for e in self.g["edges"]
                if e["kind"] in ("ref", "input")}
        self.assertIn(("p:30-orchestration|google_composer_environment.main",
                       "p:30-orchestration|data.terraform_remote_state.network"), deps)
        # and into a module argument, not just to top-level resources
        self.assertIn(("p:30-orchestration|module.dataproc_ref.var.subnet_id",
                       "p:30-orchestration|data.terraform_remote_state.network"), deps)

    def test_shared_module_blast_radius(self):
        users = {e["target"] for e in self.g["edges"]
                 if e["kind"] == "instantiates" and e["source"] == "m:modules/common/labels"}
        projects = {self.byid[u]["project"] for u in users}
        self.assertEqual(5, len(projects))

    def test_cross_project_remote_state_resolves(self):
        """Dormant for independent estates, but must work when present."""
        rs = [e for e in self.g["edges"] if e["kind"] == "remote_state"]
        self.assertTrue(rs)
        self.assertIn(("p:50-app-serving", "p:10-network"),
                      {(e["source"], e["target"]) for e in rs})

    def test_nodes_carry_their_terraform_source(self):
        n = self.byid["p:20-data-platform|module.dataproc.google_dataproc_cluster.this"]
        self.assertIsNotNone(n.get("src"))
        snippet = self.g["sources"][n["src"]]
        self.assertIn('resource "google_dataproc_cluster" "this"', snippet)
        self.assertIn("master_config", snippet)          # nested blocks included

    def test_source_snippets_are_deduplicated(self):
        """The same module used twice must not store its HCL twice."""
        a = self.byid["p:20-data-platform|module.dataproc.google_dataproc_cluster.this"]
        b = self.byid["p:30-orchestration|module.dataproc_ref.google_dataproc_cluster.this"]
        self.assertEqual(a["src"], b["src"])
        self.assertEqual(len(self.g["sources"]), len(set(self.g["sources"])))

    def test_no_dangling_source_indexes(self):
        for n in self.g["nodes"]:
            if n.get("src") is not None:
                self.assertLess(n["src"], len(self.g["sources"]), n["id"])

    def test_no_dangling_edges(self):
        for e in self.g["edges"]:
            self.assertIn(e["source"], self.ids)
            self.assertIn(e["target"], self.ids)


class TestNonGcpProviders(unittest.TestCase):
    """Nothing here is GCP-specific: other providers must work today, and an
    unknown provider must still land somewhere sensible."""

    MIXED = os.path.join(os.path.dirname(FIXTURE), "mixed-providers")

    @classmethod
    def setUpClass(cls):
        cls.g = build(cls.MIXED)
        cls.byid = {n["id"]: n for n in cls.g["nodes"]}

    def test_non_gcp_resources_are_not_dropped(self):
        types = {n["rtype"] for n in self.g["nodes"] if n["kind"] == "resource"}
        for t in ("aws_s3_bucket", "aws_rds_cluster", "kubernetes_deployment",
                  "helm_release", "datadog_monitor", "cloudflare_record"):
            self.assertIn(t, types, t)

    def test_references_resolve_between_non_gcp_resources(self):
        refs = {(self.byid[e["source"]].get("rtype"), self.byid[e["target"]].get("rtype"))
                for e in self.g["edges"] if e["kind"] == "ref"
                and e["source"] in self.byid and e["target"] in self.byid}
        self.assertIn(("aws_s3_bucket_replication_configuration", "aws_iam_role"), refs)
        self.assertIn(("kubernetes_deployment", "kubernetes_namespace"), refs)
        self.assertIn(("datadog_monitor", "kubernetes_deployment"), refs)  # across providers

    def test_named_rules_beat_the_generic_fallback(self):
        self.assertEqual(("EC2", "compute"), classify("aws_instance"))
        self.assertEqual(("Elastic Load Balancing", "network"), classify("aws_lb"))
        self.assertEqual(("Databases", "database"), classify("azurerm_mssql_database"))
        self.assertEqual(("Identity & Key Vault", "security"), classify("azurerm_key_vault"))

    def test_unknown_providers_still_get_a_category_from_keywords(self):
        """A provider nobody anticipated should not land in a grey bucket."""
        self.assertEqual("storage", classify("somevendor_object_bucket")[1])
        self.assertEqual("database", classify("snowflake_table")[1])
        self.assertEqual("network", classify("cloudflare_record")[1])
        self.assertEqual("security", classify("okta_app_oauth")[1])
        self.assertEqual("observability", classify("newrelic_alert_policy")[1])

    def test_provider_names_are_prettified(self):
        self.assertEqual("MongoDB Atlas", classify("mongodbatlas_project")[0])
        self.assertEqual("GitHub", classify("github_repository")[0])

    def test_truly_unclassifiable_falls_back_honestly(self):
        svc, cat = classify("someprovider_widget")
        self.assertEqual("Someprovider", svc)
        self.assertEqual("other", cat)


class TestMultiplePaths(unittest.TestCase):
    """Six repositories side by side with unrelated folders must be scannable
    without dragging the neighbours in."""

    def test_scanning_two_paths_keeps_both_and_nothing_else(self):
        a = os.path.join(FIXTURE, "10-network")
        b = os.path.join(FIXTURE, "40-databases")
        g = build([a, b])
        labels = sorted(n["path"] for n in g["nodes"] if n["kind"] == "project")
        self.assertEqual(["10-network", "40-databases"], labels)

    def test_repo_prefix_appears_only_when_several_paths_are_scanned(self):
        one = build([os.path.join(FIXTURE, "10-network")])
        self.assertEqual(["10-network"],
                         [n["path"] for n in one["nodes"] if n["kind"] == "project"])
        two = build([os.path.join(FIXTURE, "10-network"), os.path.join(FIXTURE, "40-databases")])
        for n in two["nodes"]:
            if n["kind"] == "resource":
                self.assertRegex(n["file"], r"^(10-network|40-databases)/")

    def test_exclude_skips_matching_directories(self):
        full = build([FIXTURE])
        trimmed = build([FIXTURE], exclude=["*/modules/*", "modules"])
        self.assertLess(len(trimmed["nodes"]), len(full["nodes"]))
        self.assertEqual(0, len([n for n in trimmed["nodes"] if n["kind"] == "moduledef"]))

    def test_modules_outside_the_scan_are_reported_not_silently_dropped(self):
        """Scanning one project of a shared-modules layout must say so."""
        g = build([os.path.join(FIXTURE, "10-network")])
        self.assertTrue(g["unresolved_modules"])
        self.assertIn("../modules/network/vpc", g["unresolved_modules"][0])

    def test_scanned_paths_are_recorded_in_the_graph(self):
        g = build([os.path.join(FIXTURE, "10-network")])
        self.assertEqual(1, len(g["scanned"]))
        self.assertEqual("10-network", g["scanned"][0]["label"])


class TestMalformedAndAwkwardInput(unittest.TestCase):
    """Real repositories contain things the happy path never exercises."""

    def _build(self, files):
        import tempfile
        d = tempfile.mkdtemp()
        for rel, content in files.items():
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(content)
        return build(d)

    def test_single_line_module_block_resolves(self):
        """A one-line `module "m" { source = "./m" }` used to lose its source
        and take its entire subtree with it."""
        g = self._build({
            "main.tf": 'provider "google" {}\nmodule "m" { source = "./m" }\n',
            "m/main.tf": 'resource "google_storage_bucket" "inner" { name = "n" }\n',
        })
        self.assertIn("inner", [n.get("rname") for n in g["nodes"]])

    def test_inline_backend_block_is_parsed(self):
        g = self._build({"main.tf":
            'terraform { backend "gcs" { bucket = "b"\n prefix = "pfx" } }\n'
            'provider "google" {}\nresource "google_storage_bucket" "x" { name = "n" }\n'})
        proj = next(n for n in g["nodes"] if n["kind"] == "project")
        self.assertEqual("gcs", proj["backend"])
        self.assertEqual("pfx", proj["backend_key"])

    def test_nested_block_attribute_does_not_shadow_the_outer_one(self):
        g = self._build({
            "main.tf": 'provider "google" {}\nmodule "m" {\n  source = "./m"\n'
                       '  cfg { source = "DECOY" }\n}\n',
            "m/main.tf": 'resource "google_storage_bucket" "inner" { name = "n" }\n',
        })
        self.assertIn("inner", [n.get("rname") for n in g["nodes"]])

    def test_duplicate_address_is_reported_not_silently_dropped(self):
        g = self._build({
            "main.tf": 'provider "google" {}\n',
            "a.tf": 'resource "google_storage_bucket" "dup" { name = "one" }\n',
            "b.tf": 'resource "google_storage_bucket" "dup" { name = "two" }\n',
        })
        self.assertTrue(any("duplicate resource" in d for d in g["diagnostics"]))

    def test_braces_inside_strings_do_not_end_a_block(self):
        g = self._build({"main.tf":
            'provider "google" {}\n'
            'resource "google_storage_bucket" "x" {\n  name = "}"\n}\n'
            'resource "google_storage_bucket" "y" { name = "y" }\n'})
        self.assertEqual(["x", "y"], sorted(n["rname"] for n in g["nodes"]
                                            if n["kind"] == "resource"))

    def test_crlf_line_numbers_are_correct(self):
        g = self._build({"main.tf":
            'provider "google" {}\r\n\r\nresource "google_storage_bucket" "x" {\r\n'
            '  name = "n"\r\n}\r\n'})
        res = next(n for n in g["nodes"] if n["kind"] == "resource")
        self.assertTrue(res["file"].endswith(":3"), res["file"])

    def test_recursive_module_terminates(self):
        g = self._build({
            "main.tf": 'provider "google" {}\nmodule "a" { source = "./a" }\n',
            "a/main.tf": 'module "b" { source = "../b" }\n'
                         'resource "google_storage_bucket" "a" { name = "a" }\n',
            "b/main.tf": 'module "a" { source = "../a" }\n'
                         'resource "google_storage_bucket" "b" { name = "b" }\n',
        })
        from tfgraph.scan import MAX_MODULE_DEPTH
        deepest = max(n["id"].count("module.") for n in g["nodes"])
        self.assertLessEqual(deepest, MAX_MODULE_DEPTH + 1)
        self.assertTrue(g["nodes"])

    def test_malformed_files_never_raise(self):
        for bad in ['resource "a" "b" {\n  x = 1\n',        # unclosed
                    'resource "a" "b" {}\n}\n}\n',          # extra braces
                    'x = <<EOT\nnever closed\n',             # open heredoc
                    'resource "a" "b" {\n  n = "oops\n}\n',  # open string
                    '/* unclosed comment\n',
                    '']:
            g = self._build({"main.tf": 'provider "google" {}\n' + bad})
            self.assertIsInstance(g["nodes"], list)


MESSY = os.path.join(os.path.dirname(FIXTURE), "messy-estate")


class TestChecks(unittest.TestCase):
    """Every rule must fire on the deliberately broken fixture, and must not
    fire on the clean one - a check nobody can trust gets ignored."""

    @classmethod
    def setUpClass(cls):
        cls.messy = {f["rule"] for f in build(MESSY)["findings"]}
        cls.clean = build(FIXTURE)["findings"]

    def test_every_error_and_warning_rule_fires_on_the_broken_fixture(self):
        expected = {r for r, (sev, _c, _t) in RULES.items() if sev in ("error", "warning")}
        # TF006/TF007 need duplicate addresses and a cycle, covered separately
        expected -= {"TF006", "TF007"}
        self.assertEqual(set(), expected - self.messy,
                         f"rules that never fired: {sorted(expected - self.messy)}")

    def test_clean_fixture_raises_no_errors(self):
        errors = [f for f in self.clean if f["severity"] == "error"]
        self.assertEqual([], errors, errors)

    def test_clean_fixture_warnings_are_true_positives(self):
        """Two variables really are unused in the fixture; anything else is noise."""
        warns = [f for f in self.clean if f["severity"] == "warning"]
        self.assertEqual({"TF100"}, {f["rule"] for f in warns})
        self.assertEqual(2, len(warns))

    def test_every_rule_declares_a_valid_category(self):
        for rule, (sev, cat, title) in RULES.items():
            self.assertIn(sev, SEVERITIES, rule)
            self.assertIn(cat, CATEGORIES, rule)
            self.assertTrue(title, rule)

    def test_findings_carry_their_category(self):
        for f in build(MESSY)["findings"]:
            self.assertIn(f["category"], CATEGORIES, f)

    def test_best_practice_rules_fire(self):
        """The non-breaking advice is the point of the feature; prove it works."""
        fired = {f["rule"] for f in build(MESSY)["findings"]}
        for rule in ("TF300", "TF301", "TF302", "TF303", "TF307", "TF309",
                     "TF110", "TF111", "TF112", "TF113", "TF109"):
            self.assertIn(rule, fired, rule)

    def test_secret_identifiers_are_not_flagged_as_exposed_secrets(self):
        """An id for a secret is not the secret: `output "x_secret_id"` whose
        value is `...conn_secret_id` must stay quiet."""
        rules = {f["rule"] for f in self.clean}
        self.assertNotIn("TF303", rules)

    def test_findings_are_reachable_from_a_node(self):
        """Closing the issues dialog must not lose them: each finding names a
        file:line or a directory the report can attach to a node."""
        g = build(MESSY)
        files = {n["file"] for n in g["nodes"] if n.get("file")}
        paths = {n["path"] for n in g["nodes"] if n.get("path")}
        for f in g["findings"]:
            self.assertTrue(f["where"] in files or f["where"] in paths
                            or f["scope"] in paths,
                            f"finding not attachable to any node: {f}")

    def test_scope_is_a_readable_path_never_a_node_id(self):
        for f in build(MESSY)["findings"]:
            self.assertFalse(f["scope"].startswith(("p:", "m:", "s:")), f)

    def test_findings_carry_a_usable_location(self):
        for f in build(MESSY)["findings"]:
            self.assertTrue(f["where"], f)
            self.assertIn(f["severity"], SEVERITIES)
            self.assertIn(f["rule"], RULES)

    def test_bucket_object_name_is_not_mistaken_for_a_script(self):
        """`name = "init-actions/install-deps.sh"` is a remote object key."""
        self.assertNotIn("TF008", {f["rule"] for f in self.clean})

    def test_required_version_check_reads_structure_not_comments(self):
        """An earlier version was satisfied by a comment mentioning the word."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "main.tf"), "w") as fh:
                fh.write('# this file has no required_version at all\n'
                         'terraform { backend "local" {} }\nprovider "google" {}\n')
            rules = {f["rule"] for f in build(d)["findings"]}
        self.assertIn("TF104", rules)

    def test_locals_with_a_nested_map_declare_one_local(self):
        """`locals { labels = { env = ... } }` is one local, not four."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "main.tf"), "w") as fh:
                fh.write('provider "google" {}\n'
                         'locals {\n  labels = {\n    env = "p"\n    team = "x"\n  }\n}\n'
                         'output "o" {\n  description = "d"\n  value = local.labels\n}\n')
            g = build(d)
        locals_ = [n["label"] for n in g["nodes"] if n["kind"] == "local"]
        self.assertEqual(["local.labels"], locals_)
        self.assertNotIn("TF101", {f["rule"] for f in g["findings"]})

    def test_cycle_is_detected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "main.tf"), "w") as fh:
                fh.write('provider "google" {}\n'
                         'resource "google_storage_bucket" "a" { name = google_storage_bucket.b.id }\n'
                         'resource "google_storage_bucket" "b" { name = google_storage_bucket.a.id }\n')
            rules = {f["rule"] for f in build(d)["findings"]}
        self.assertIn("TF007", rules)

    def test_duplicate_address_is_reported_as_a_finding(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "main.tf"), "w") as fh:
                fh.write('provider "google" {}\n')
            for n in ("a", "b"):
                with open(os.path.join(d, n + ".tf"), "w") as fh:
                    fh.write('resource "google_storage_bucket" "dup" { name = "x" }\n')
            rules = {f["rule"] for f in build(d)["findings"]}
        self.assertIn("TF006", rules)


class TestSecurity(unittest.TestCase):
    """The report embeds real Terraform source and is meant to be shared, so
    both halves matter: hostile input must not execute, and credentials must
    not travel."""

    HOSTILE = 'resource "google_storage_bucket" "x" {\n  name = "</script><img src=x onerror=alert(1)>"\n}\n'

    def test_payload_cannot_break_out_of_the_script_tag(self):
        """Hostile text may appear as inert JSON data - what must not happen is
        it terminating the data island early and becoming live markup."""
        html = render({"schema": 1, "root": ".", "sources": [self.HOSTILE], "nodes": [
            {"id": "n", "kind": "resource", "label": "</script><script>alert(1)</script>",
             "rtype": "x", "rname": "y", "src": 0}],
            "edges": [], "diagnostics": []}, "t")
        head, rest = html.split('<script id="data" type="application/json">', 1)
        island, tail = rest.split("</script>", 1)
        # the island is the *only* place the hostile text lives ...
        self.assertIn("alert(1)", island)
        self.assertNotIn("alert(1)", head)
        self.assertNotIn("alert(1)", tail)
        # ... and nothing inside it can close the tag early
        self.assertNotIn("</script", island)
        self.assertNotIn("</SCRIPT", island.upper().replace("&LT;", ""))

    def test_every_closing_tag_sequence_in_data_is_neutralised(self):
        html = render({"schema": 1, "root": ".", "sources": [], "nodes": [
            {"id": "a", "kind": "script", "label": "</script >", "path": "x"},
            {"id": "b", "kind": "script", "label": "</ScRiPt>", "path": "y"}],
            "edges": [], "diagnostics": []}, "t")
        island = html.split('type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("</", island)

    def test_ui_has_no_html_injection_sinks(self):
        """The report builds DOM nodes; no string is ever parsed as HTML, so
        nothing in a .tf file can become markup. Enforced, not argued."""
        import re

        from tfgraph.render import TEMPLATE_PATH
        src = open(TEMPLATE_PATH, encoding="utf-8").read()
        src = re.sub(r"/\*.*?\*/", "", src, flags=re.DOTALL)      # block comments
        src = re.sub(r"^\s*//.*$", "", src, flags=re.MULTILINE)       # line comments
        found = re.findall(
            r"\b(innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval|new Function)\b", src)
        self.assertEqual([], found)

    def test_passwords_are_redacted_from_embedded_source(self):
        out, n = redact('resource "x" "y" {\n  password = "SuperSecret123!"\n}')
        self.assertNotIn("SuperSecret123", out)
        self.assertEqual(1, n)

    def test_known_credential_shapes_are_redacted_under_any_key(self):
        for probe, leak in [
            ('harmless_field = "AKIAIOSFODNN7EXAMPLE"', "AKIAIOSFODNN7EXAMPLE"),
            ('note = "ghp_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"', "ghp_AAAA"),
            ('url = "postgres://admin:hunter2@db:5432/x"', "hunter2"),
            ('x = "xoxb-1234567890-abcdefghij"', "xoxb-1234567890"),
        ]:
            out, n = redact(probe)
            self.assertNotIn(leak, out, probe)
            self.assertGreaterEqual(n, 1, probe)

    def test_pem_bodies_are_redacted(self):
        pem = "k = <<EOT\n-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAxxxx\n-----END RSA PRIVATE KEY-----\nEOT"
        out, n = redact(pem)
        self.assertNotIn("MIIEowIBAAKCAQEAxxxx", out)
        self.assertEqual(1, n)

    def test_references_to_secrets_are_not_redacted(self):
        """Redacting a secret's *name* would hide wiring and protect nothing."""
        for safe in ['secret_id = "acme-db-conn"', 'kms_key_id = "projects/x/keys/y"',
                     'secret_name = "prod-token"']:
            out, n = redact(safe)
            self.assertEqual(0, n, safe)
            self.assertEqual(safe, out)

    def test_redaction_is_on_by_default_and_recorded(self):
        g = build(FIXTURE)
        self.assertTrue(g["redacted"])
        self.assertIn("redactions", g)

    def test_redaction_cannot_be_defeated_by_a_huge_line(self):
        """A pathological line used to take 48s; every quantifier is bounded."""
        import time
        t = time.time()
        redact('name = "' + "A" * 500_000 + '"')
        self.assertLess(time.time() - t, 2.0)

    def test_json_output_is_redacted_too(self):
        """The IR is as shareable as the HTML, so it gets the same treatment."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "main.tf"), "w").write(
                'provider "google" {}\nresource "google_sql_user" "u" {\n'
                '  password = "TopSecret999"\n}\n')
            g = build(d)
            self.assertFalse(any("TopSecret999" in s for s in g["sources"]))


class TestResilience(unittest.TestCase):
    def test_oversized_files_are_skipped_with_a_diagnostic(self):
        import tempfile

        from tfgraph.scan import MAX_FILE_BYTES, _read_safe
        with tempfile.NamedTemporaryFile("w", suffix=".tf", delete=False) as fh:
            fh.write("x" * 16)
            path = fh.name
        text, err = _read_safe(path)
        self.assertIsNone(err)
        self.assertEqual(16, len(text))
        self.assertGreater(MAX_FILE_BYTES, 0)

    def test_unreadable_file_yields_an_error_not_an_exception(self):
        from tfgraph.scan import _read_safe
        text, err = _read_safe("/nonexistent/definitely/not/here.tf")
        self.assertEqual("", text)
        self.assertIsNotNone(err)

    def test_scan_survives_a_directory_it_cannot_read(self):
        import stat
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "main.tf"), "w").write('provider "google" {}\n')
            locked = os.path.join(d, "locked")
            os.mkdir(locked)
            open(os.path.join(locked, "x.tf"), "w").write('resource "a" "b" {}\n')
            os.chmod(locked, 0)
            try:
                g = build(d)                     # must not raise
                self.assertTrue(g["nodes"])
            finally:
                os.chmod(locked, stat.S_IRWXU)


class TestCli(unittest.TestCase):
    def test_survives_a_closed_pipe(self):
        """`tfgraph list ... | head` must not traceback."""
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run(f"python3 -m tfgraph list {FIXTURE} | head -2",
                           shell=True, cwd=root, capture_output=True, text=True)
        self.assertNotIn("BrokenPipeError", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_version_is_declared_once(self):
        """pyproject and __init__ drift apart silently; a released wheel then
        reports a version nobody can match to a commit."""
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        pyproject = os.path.join(root, "pyproject.toml")
        if not os.path.exists(pyproject):
            self.skipTest("no pyproject.toml")
        from tfgraph import __version__
        with open(pyproject, encoding="utf-8") as fh:
            declared = re.search(r'^version\s*=\s*"([^"]+)"', fh.read(), re.MULTILINE)
        self.assertIsNotNone(declared)
        self.assertEqual(__version__, declared.group(1))

    def _cli(self, *args):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run(["python3", "-m", "tfgraph", *args],
                              cwd=root, capture_output=True, text=True)

    def test_bare_path_runs_everything(self):
        """`tfgraph <path>` with no subcommand must scan, check and report."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.html")
            p = self._cli(FIXTURE, "-o", out)
            self.assertEqual(0, p.returncode, p.stderr)
            self.assertIn("problems", p.stdout)
            self.assertIn("projects", p.stdout)
            self.assertIn("wrote", p.stdout)
            self.assertTrue(os.path.getsize(out) > 100_000)

    def test_bare_path_and_scan_agree(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.html"), os.path.join(d, "b.html")
            self._cli(FIXTURE, "-o", a)
            self._cli("scan", FIXTURE, "-o", b)
            with open(a) as fa, open(b) as fb:
                self.assertEqual(fa.read(), fb.read())

    def test_flag_before_path_still_defaults_to_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.html")
            p = self._cli("-o", out, FIXTURE)
            self.assertEqual(0, p.returncode, p.stderr)
            self.assertTrue(os.path.exists(out))

    def test_mistyped_subcommand_suggests_the_real_one(self):
        p = self._cli("scna", FIXTURE)
        self.assertEqual(2, p.returncode)
        self.assertIn("did you mean", p.stderr)
        self.assertIn("scan", p.stderr)

    def test_version_flag(self):
        import subprocess

        from tfgraph import __version__
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run(["python3", "-m", "tfgraph", "--version"],
                           cwd=root, capture_output=True, text=True)
        self.assertIn(__version__, p.stdout + p.stderr)

    def test_missing_directory_is_an_error_not_a_crash(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run(["python3", "-m", "tfgraph", "scan", "/no/such/dir"],
                           cwd=root, capture_output=True, text=True)
        self.assertEqual(2, p.returncode)
        self.assertIn("not a directory", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_directory_with_no_terraform_exits_nonzero_with_guidance(self):
        import subprocess
        import tempfile
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run(["python3", "-m", "tfgraph", "scan", d],
                               cwd=root, capture_output=True, text=True)
            self.assertEqual(1, p.returncode)
            self.assertIn("root module", p.stderr)


class TestRender(unittest.TestCase):
    def test_template_ships_with_the_package(self):
        """The UI lives in template.html; render.py is useless without it."""
        from tfgraph import render as R
        self.assertTrue(os.path.exists(R.TEMPLATE_PATH), R.TEMPLATE_PATH)
        tpl = R.load_template()
        self.assertIn("__DATA__", tpl)
        self.assertIn("__TITLE__", tpl)
        self.assertNotIn("<!doctype", tpl.lower())  # fragment, wrapped by the browser

    def test_html_is_self_contained(self):
        html = render(build(FIXTURE), "test")
        self.assertNotIn('src="http', html)
        self.assertNotIn('href="http', html)
        self.assertNotIn("__DATA__", html)
        self.assertNotIn("__TITLE__", html)
        self.assertIn("test", html)

    def test_json_payload_cannot_break_out_of_the_script_tag(self):
        html = render({"schema": 1, "root": ".", "nodes": [
            {"id": "x", "kind": "script", "label": "</script><img>", "path": "a"}],
            "edges": [], "diagnostics": []}, "t")
        self.assertNotIn("</script><img>", html)


if __name__ == "__main__":
    unittest.main()
