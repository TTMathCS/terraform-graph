# terraform-graph

Scan a tree of Terraform projects and produce an interactive, drill-down graph
as a single HTML file.

> **Status: design phase.** No code yet. Read the two documents below before
> writing any.

## Documents

- **[docs/landscape.md](docs/landscape.md)** — what already exists on the
  market, what's dead, and where the gap is.
- **[docs/architecture.md](docs/architecture.md)** — the five design decisions
  and the MVP order.

## The short version

**Does this already exist?** Partly.

- [TerraVision](https://github.com/patrickchugh/terravision) (AGPL-3.0) is the
  closest: parses HCL directly with no credentials and emits interactive HTML
  with cloud icons. **Try it against your repo before building anything.**
- [InfraMap](https://github.com/cycloidio/inframap) and
  [terraform-graph-beautifier](https://github.com/pcasteran/terraform-graph-beautifier)
  are alive and useful, but single-root-module and static.
- Rover (last release **July 2022**), Blast Radius (unmaintained), Terramaid
  (**archived Jul 2026**) and Pluralith (perpetual alpha) are all effectively
  dead — despite being the top search results.
- **HashiCorp/IBM shipped [Infragraph](https://www.hashicorp.com/en/blog/hcp-terraform-powered-by-infragraph-limited-availability-launch)**
  — public preview May 2026, limited availability to HCP Terraform Standard and
  Premium (US instances) since 30 Jun 2026. It graphs *deployed* resources via
  cloud connectors and correlates them with the IaC that manages them. Powerful,
  but it answers "what is running and who owns it", not "what does this code
  build" — and it needs HCP plus cloud credentials.
  [Details and comparison.](docs/landscape.md#4a-infragraph-in-detail--and-why-it-isnt-this-projects-competitor)

**What nobody does**, and therefore what this project is for:

1. Many root modules at once — an estate view, not one `apply` unit.
2. No `terraform init`, no providers, no cloud credentials — pure static HCL,
   so it runs on any checkout in CI.
3. Cross-project edges (`terraform_remote_state`, shared data sources,
   hard-coded ARNs) — the coupling that actually causes outages.
4. Drill-down as the primary interaction: estate → project → module →
   resource → source line.
5. One self-contained HTML file, publishable to GitHub Pages.

## Planned shape

```
tfgraph scan ./infra -o graph.html     # static HCL, no credentials
tfgraph scan ./infra -o graph.json     # the IR; renderers are plugins
tfgraph scan ./infra --plan plan.json  # optional overlay: real counts and IDs
```

Go (for `hashicorp/hcl/v2` — the expression AST is where the edges live),
Cytoscape.js + elkjs for compound-node drill-down.
