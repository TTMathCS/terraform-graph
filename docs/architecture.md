# Design notes

Five decisions that determine whether this project works. Each one has a
recommendation, not a menu.

## D1 — Static HCL parse, with plan/state as an optional overlay

Two possible inputs:

- **Static HCL** (`.tf`, `.tfvars`): works on any checkout, no `terraform
  init`, no provider downloads, no cloud credentials, scans a hundred projects
  in seconds. Gives you the module tree, resource/data declarations, provider
  config, references and `depends_on`, and remote-state wiring.
  Cannot resolve `count`/`for_each` expansion, computed attributes, or the
  contents of registry/git modules that aren't vendored.
- **`terraform show -json`** (plan or state): exact resource instances, real
  IDs, real counts, change actions. Requires init + credentials, one project
  at a time, slow.

**Do static-first, and design the plan/state path as an overlay that enriches
existing nodes — never as a second pipeline.** Static gets you the estate view
that nothing else on the market offers; the overlay gets you accuracy where
someone cares enough to run a plan. If you build plan-first you rebuild Rover,
which already exists and is already stale.

## D2 — Written in Python 3 (stdlib only), not Go

> **Revised.** This section originally chose Go. The constraint that changed it:
> the tool must run on a laptop with nothing installed, and the estate is ~6
> projects, where Go's single-binary distribution and speed stop being
> decisive. Python 3 ships on every macOS and Linux box, so `git clone && python3
> -m tfgraph scan` has no install step at all. The IR (D3) is unchanged, so a Go
> reimplementation later would not touch the renderer.

The cost is real and worth naming: `hashicorp/hcl/v2` gives a guaranteed-correct
expression AST, and we now hand-roll that. The mitigation is a lexer that blanks
comments, string literals and heredoc bodies *while preserving byte offsets*
(so `file:line` stays exact and interpolation interiors survive), plus a
diagnostics channel surfaced in the report for anything it could not parse.
Regex over raw source — the thing the original draft warned against — is not
used for reference extraction.

## D2 (original) — the case for Go

The reference-extraction step is the entire product, and the libraries for it
are first-party Go:

- `github.com/hashicorp/hcl/v2` + `hclsyntax` — real expression AST
- `github.com/hashicorp/terraform-config-inspect` — module-level inspection
- `github.com/hashicorp/terraform-json` — typed `show -json` structs

Go also ships one static binary, which matters for CI adoption.

Python (`python-hcl2`) and JS (`tmccombs/hcl2json`) both flatten expressions to
strings, so you lose the traversal structure that tells you
`aws_subnet.public.id` is an edge to `aws_subnet.public`. Recovering that with
regex is the road to a tool nobody trusts.

**How to find edges:** walk `hclsyntax.Expression` and collect
`hcl.Traversal`s. A traversal rooted at `aws_vpc` / `module` / `data` / `var` /
`local` *is* the dependency edge. This is how Terraform itself does it. Do not
shell out to `terraform graph`.

## D3 — A versioned JSON IR is the product; renderers are plugins

Emit `graph.json` and keep every renderer behind it.

```
Node   { id, kind, name, project, module_path, provider, source: {file, line}, attrs }
Edge   { from, to, kind, source: {file, line} }

kind (node)  repo | project | module_call | resource | data | variable |
             output | local | provider | backend
kind (edge)  contains | references | depends_on | provider | module_source |
             remote_state | implicit
```

Two rules that pay off later:

- **Every node carries `file:line`.** Click a node → jump to the source line on
  GitHub. This single feature is why people keep a tool like this open.
- **Version the schema** (`"schema": 1`). The IR is what other things consume:
  the HTML renderer, a Mermaid/DOT/D2 exporter, a CI diff ("what changed in the
  graph in this PR"), a policy check, an MCP server that lets an LLM answer
  "what depends on this security group".

## D4 — Rendering: Cytoscape.js + ELK, one self-contained HTML file

**Pick Cytoscape.js.** It supports *compound nodes* natively — a parent box
containing children — which is precisely the "module box containing resources,
expand and collapse" interaction you need. Pair it with `elkjs` for layered
layout of nested graphs.

Rejected alternatives, and why:

- **Graphviz-WASM** (`@hpcc-js/wasm`) — great static layout, poor interaction model.
- **React Flow** — nicer chrome, but you build layout and nesting yourself.
- **D3 + dagre** — you are now writing a layout engine.
- **Mermaid** — fine as an *export* target for READMEs; hopeless past ~50 nodes.

**Never render the whole graph.** Render one level at a time:

| Level | Nodes | Edges |
|---|---|---|
| Estate | one per project (root module) | aggregated cross-project deps, labelled with a count |
| Project | module calls + top-level resources | aggregated per module |
| Module | resources and data sources | real references |
| Resource | detail panel: attributes, source link, in/out edges | — |

Aggregate edges to the current level and show the multiplicity ("12 refs").
Expanding is cheap; rendering 5,000 nodes at once is not.

Ship it as a **single HTML file with the IR inlined as JSON**. No server (that
was Rover's adoption problem), no external CDN. `tfgraph scan ./ -o graph.html`
→ upload to GitHub Pages from CI → infrastructure docs that cannot drift.

## D5 — Cross-project edges are the differentiator

This is the part no open-source tool does. Detect, in rough order of value:

1. `data "terraform_remote_state"` — an explicit, resolvable edge to another
   project's state. Match its config to a project's `backend` block.
2. **Output → variable matching** across projects (name + type heuristics),
   flagged as *inferred* so it's visually distinct from a proven edge.
3. Provider data-source lookups by tag/name (`data "aws_vpc" { tags = ... }`).
4. Hard-coded ARNs / IDs appearing in one project that another project creates.
   Noisy, but this is exactly the coupling people don't know they have.

Render inferred edges dashed. Being honest about confidence is what makes the
graph trustworthy.

---

## MVP order

1. **Discovery** — walk the tree, classify each directory as root module vs
   shared module (heuristic: presence of `backend`/`provider` blocks or
   `*.tfvars`; a directory of only `variable`/`output`/`resource` with no
   backend is a shared module). Emit an inventory. *Ship this alone first — a
   plain "here are your 47 root modules and which modules they share" table is
   already useful and validates the walker.*
2. **Parse + IR** — HCL blocks and traversal-derived edges → `graph.json`.
3. **HTML renderer** — three levels, search, detail panel with source links.
4. **`show -json` overlay** — real counts, IDs, drift/change colouring.
5. **Cross-project edges** — remote state first, inferred second.

**Not in v1:** cloud-provider icons and architecture-diagram aesthetics (that's
TerraVision's game and it's a deep well), cost, drift detection, policy.

## One naming note

The repo is called `terraform-graph`, which is also the name of the built-in
command. Expect permanent confusion in issues and search results. Consider a
distinct binary name — `tfmap`, `tfatlas`, `tfestate` — even if the repo name
stays.
