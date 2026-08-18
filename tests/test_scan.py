"""Smoke tests over examples/gcp-estate. Stdlib unittest, no dependencies.

    python3 -m unittest discover -s tests -v

The parser is hand-written, so these assertions are the safety net: they pin
the discovery heuristics, the nested-module addressing, and the reference
chains that cross module boundaries.
"""

from __future__ import annotations

import os
import sys
import unittest
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tfgraph import hcl                                    # noqa: E402
from tfgraph.services import classify           # noqa: E402
from tfgraph.render import render                          # noqa: E402
from tfgraph.scan import build, discover                   # noqa: E402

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
