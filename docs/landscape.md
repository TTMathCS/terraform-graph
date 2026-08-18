# Terraform visualization: what already exists (researched 2026-08)

Before writing code, here is the state of the market. Everything below was
verified against the projects' own pages in August 2026.

## 1. Built into the tool

| Thing | What you get | Why it isn't enough |
|---|---|---|
| `terraform graph` | Graphviz DOT of the internal dependency graph | Includes provider/var/root plumbing nodes, unreadable past ~30 resources, no drill-down, single root module only |
| `terraform show -json` (plan or state) | Stable, documented JSON of every resource + change action | Data, not a picture. This is the API everything else builds on |
| `tofu graph` / `tofu show -json` | Same for OpenTofu | Same |

**Takeaway:** `terraform show -json` is the contract you should build against.
It is versioned and supported. Do not scrape `terraform graph` DOT output.

## 2. Open source — still alive

| Tool | Stars | License | Input | Output | Notes |
|---|---|---|---|---|---|
| [InfraMap](https://github.com/cycloidio/inframap) | 2.1k | MPL-2.0 | tfstate (v3/v4) or HCL | DOT / PNG | Filters to "relevant" resources per provider (AWS best). Clean, but static image, no drill-down, and it drops resources/edges by design |
| [TerraVision](https://github.com/patrickchugh/terravision) | 1.6k | **AGPL-3.0** | HCL directly (no state, no creds), or plan.json, or graph.dot | PNG / SVG / PDF / drawio / interactive HTML | Closest thing to your idea. Official cloud icons, VPC/subnet grouping, clickable HTML with search + pan/zoom. AWS 200+ services, GCP/Azure partial. AGPL matters if you ever distribute |
| [terraform-graph-beautifier](https://github.com/pcasteran/terraform-graph-beautifier) | 390 | Apache-2.0 | `terraform graph` DOT | Cytoscape.js HTML / cyto-json / clean DOT | Small, composable, Go. Strips Terraform's junk nodes. A good reference implementation for the render half |
| [terraform-visual](https://github.com/hieven/terraform-visual) | — | MIT | plan JSON | HTML report | Plan-diff oriented (what's changing), not architecture |

## 3. Open source — effectively dead

| Tool | Stars | Status |
|---|---|---|
| [Rover](https://github.com/im2nguyen/rover) | 3.3k | **Last release v0.3.3, July 2022.** Still the best-known interactive explorer (local web UI on :9000, config + state + plan) but four years stale against Terraform 1.x |
| [Blast Radius](https://github.com/28mm/blast-radius) | 2.2k | Python/PyHCL + d3.js. Not compatible with modern Terraform, unmaintained |
| [Terramaid](https://github.com/RoseSecurity/Terramaid) | — | **Archived by owner 15 Jul 2026.** Was Terraform → Mermaid |
| [Pluralith](https://github.com/Pluralith/pluralith-cli) | 856 | Still labelled "Alpha", requires their hosted UI + an API key. Stalled |

Four of the six best-known names in this space are dead or stale. That is
either a warning (nobody sustained it) or an opening (nobody sustained it).

## 4. Commercial

- **[HCP Terraform powered by Infragraph](https://www.hashicorp.com/en/blog/introducing-hcp-terraform-powered-by-infragraph-in-public-preview)** — public preview since **8 May 2026** (announced at IBM Think). An event-driven knowledge graph ingesting HCP Terraform state, cloud provider APIs, and HCP Packer, with 2D/3D interactive exploration and natural-language queries. **This is the most important signal in the whole landscape.** HashiCorp/IBM is now building exactly this, first-party. It is HCP-only (qualified US customers at preview) — it does nothing for a plain `terraform` CLI user with a folder of `.tf` files.
- **Brainboard** — visual canvas that round-trips to Terraform code. Design-first, not scan-first.
- **Hava / Cloudcraft / Lucidscale** — cloud-account inventory → architecture diagrams. Reflect what's deployed, not what your code says.
- **Spacelift / env0 / Scalr** — per-stack resource views inside a TACOS platform.
- **Overmind** — plan blast-radius analysis.

## 5. The actual gap

Every open-source tool listed above shares three limits:

1. **Single root module.** They visualize one `terraform apply` unit. Nobody
   scans a tree of N projects and shows the estate.
2. **Usually needs `terraform init` + providers + credentials**, because they
   work from a plan. TerraVision is the exception.
3. **No cross-project edges.** `terraform_remote_state`, data-source lookups,
   SSM parameters, hard-coded ARNs — the wiring that actually matters in a
   multi-stack estate — is invisible to all of them.

Plus: no OSS tool treats **drill-down** (estate → project → module → resource
→ attribute) as the primary interaction, and few emit **one self-contained
HTML file** you can drop on GitHub Pages from CI.

That intersection — many projects, no credentials, cross-stack edges, one HTML
file, drill-down — is unoccupied.

## 6. Recommendation before writing code

Spend two hours, not two weekends:

1. Run **TerraVision** against your real repo. If its HTML is good enough, stop
   — but check whether AGPL-3.0 is acceptable to you.
2. Run **terraform-graph-beautifier** on one root module. That shows you what
   Cytoscape.js drill-down feels like with near-zero effort.
3. If you are on **HCP Terraform**, wait for Infragraph instead of building.

Build only if: you have many root modules, you are not on HCP, and you need
this to run on a plain checkout in CI with no cloud credentials.
