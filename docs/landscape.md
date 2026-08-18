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

- **HCP Terraform powered by Infragraph** — see the dedicated section below. The
  most important signal in the landscape, but it answers a different question
  than this project does.
- **Brainboard** — visual canvas that round-trips to Terraform code. Design-first, not scan-first.
- **Hava / Cloudcraft / Lucidscale** — cloud-account inventory → architecture diagrams. Reflect what's deployed, not what your code says.
- **Spacelift / env0 / Scalr** — per-stack resource views inside a TACOS platform.
- **Overmind** — plan blast-radius analysis.

## 4a. Infragraph in detail — and why it isn't this project's competitor

Timeline:

| Date | Milestone |
|---|---|
| 25 Sep 2025 | "Project Infragraph" previewed at HashiConf |
| 8 May 2026 | [Public preview](https://www.hashicorp.com/en/blog/introducing-hcp-terraform-powered-by-infragraph-in-public-preview) at IBM Think, qualified US HCP Terraform customers |
| 30 Jun 2026 | [Limited availability](https://www.hashicorp.com/en/blog/hcp-terraform-powered-by-infragraph-limited-availability-launch) to HCP Terraform **Standard and Premium**, US instances only |

**What it is:** a centralized, event-driven knowledge graph of your *deployed*
infrastructure, correlated with the IaC that manages it. You attach connectors
and it syncs; each node is a real resource.

- **Connectors:** AWS (100 accounts per connection), Azure, GitHub, HCP
  Terraform (one org per connection), Terraform Enterprise, HCP Packer. Only
  one instance of each connection type may be active at a time.
- **Typed property graph.** Node types like `VIRTUAL_MACHINE`, `SUBNET`,
  `VIRTUAL_NETWORK`, `VOLUME`, `ZONE`, `REGION`; edge types like `CONTAINS` and
  `ATTACHES_TO`, with direction.
- **Graph explorer + query builder** — pick node types, filter on properties,
  traverse to related resources. Low-code and JSON queries today; natural
  language described as coming. A **query catalog** ships pre-built queries and
  stores saved ones; contributor and viewer roles for sharing.
- **Layouts:** force-directed clustering, stacked-by-type, radial.
- **Signature questions it answers:** which resources are *unmanaged* by IaC,
  which are running an old Terraform version, which resources share a state
  file, security-rule and region audits, who owns what.
- **Strategic intent:** an "AI-ready control plane" — the context layer behind
  HashiCorp's MCP servers (Terraform, Vault, Vault Radar, Consul) so agents can
  reason about a real estate rather than a generic one.

**Why it does not close this project's gap:**

| | Infragraph | This project |
|---|---|---|
| Source of truth | deployed cloud resources, via cloud APIs + state | `.tf` source code |
| Requires | HCP Terraform Standard/Premium, US, cloud credentials, connectors | a git checkout |
| Answers | "what is running, who owns it, what's unmanaged" | "what does this codebase build, and what is wired to what" |
| Sees | reality, including drift and shadow IT | intent, including code paths never applied |
| Runs | as a SaaS control plane | in CI, offline, on a PR |

Infragraph cannot show you a module you wrote but never applied, cannot run on
a pull request before anything exists, and cannot be pointed at a repo you do
not have cloud credentials for. Those are exactly the cases this project
targets.

**But be honest about the overlap:** if your real question is "what does my
cloud estate look like and who owns it", Infragraph is a better answer than
anything you will build, and you should buy it rather than build. The code-side
graph is a genuinely separate product, not a cheaper version of the same one.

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
3. If you are on **HCP Terraform Standard or Premium in a US instance** and the
   question you actually want answered is about deployed resources and
   ownership, enable Infragraph instead of building. If your question is about
   what the *code* says, it will not help you.

Build only if: you have many root modules, you are not on HCP, and you need
this to run on a plain checkout in CI with no cloud credentials.
