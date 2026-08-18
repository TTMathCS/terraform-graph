# terraform-graph

Scan a tree of Terraform projects and get an interactive, drill-down dependency
graph as a **single self-contained HTML file**.

No `terraform init`. No providers. No cloud credentials. No pip install.
Python 3.9+ and nothing else.

```bash
git clone https://github.com/TTMathCS/terraform-graph
cd terraform-graph

./tfgraph-cli list /path/to/your/infra              # inventory, prints to stdout
./tfgraph-cli scan /path/to/your/infra -o infra.html
open infra.html
```

### Several repositories, one report

Each Terraform project in its own repo, cloned next to unrelated folders? Name
the ones you want — everything else in the parent directory is ignored:

```bash
tfgraph scan ~/src/foundation ~/src/network ~/src/data-platform \
             ~/src/orchestration ~/src/databases ~/src/app-serving \
             -o estate.html
```

Or keep the list in a file, one argument per line, and pass it with `@`:

```bash
cat > repos.txt <<'EOF'
scan
/Users/me/src/foundation
/Users/me/src/network
/Users/me/src/data-platform
-o
estate.html
EOF

tfgraph @repos.txt
```

Node labels are prefixed with the repository name when you scan more than one,
so two repos that both contain `modules/network` stay distinguishable. Use
`--exclude GLOB` (repeatable) to drop directories inside a repo:

```bash
tfgraph scan ~/src/*-infra --exclude '*/examples' --exclude '*/test-fixtures'
```

If a `module { source = "../shared/..." }` points outside everything you
scanned, the scan says so rather than silently showing an empty module — add
that directory to the path list to pull it in.

`tfgraph-cli` is self-locating, so it runs from any directory. Put it on your
PATH once and forget where the repo lives:

```bash
ln -s "$PWD/tfgraph-cli" ~/bin/tfgraph
tfgraph scan ~/work/infra -o infra.html
```

(`python3 -m tfgraph ...` also works, but only from inside the repo.)

Try it against the bundled fixture first:

```bash
python3 -m tfgraph scan examples/gcp-estate -o /tmp/estate.html
```

## What you get

Four levels of drill-down, each a dependency graph of that scope:

| Level | Shows |
|---|---|
| **Estate** | every root project, every shared module, every script — grouped, not chained, because projects are usually peers |
| **Project** | that project's top-level resources and module calls |
| **Module** | a module's resources and its child modules — recursively, to any depth |
| **Detail** | type, GCP service, `file:line`, **the actual Terraform source** of that block, and every inbound/outbound dependency as a clickable list |

Double-click to drill in, `Esc` to go up, `/` to search, `f` to fit.
Click any node to isolate its dependencies; click a dependency in the detail
panel to jump straight to it.

## Why not an existing tool

Measured, not read — see [docs/landscape.md §4b](docs/landscape.md):

- Everything else works on **one root module** at a time. None scan a tree.
- Most need a working `terraform init`, so they need the provider registry and
  often cloud credentials. This runs on a bare checkout, in CI, offline.
- None follow **nested modules** into grandchildren and keep the dependency
  chain intact across the `var`/`output` plumbing between them.
- InfraMap's per-provider grouping is AWS-only; TerraVision's GCP support is
  partial. On GCP the off-the-shelf options are weaker still.

## What it understands

**Nested modules.** Modules are instantiated per project and addressed exactly
as Terraform addresses them:

```
p:50-app-serving|module.mig.module.template.google_compute_instance_template.this
```

The same shared module used by two projects yields two independent instances.

**Dependencies across module boundaries.** A reference chain is not cut at a
module call — the child's `var.x` is wired to whatever the parent passed in:

```
module.lb.module.backend.google_compute_backend_service.this
  -> module.lb.module.backend.var.health_check_id
  -> module.lb.var.health_check_id
  -> module.mig.output.health_check_id
  -> module.mig.google_compute_health_check.this
```

**Shared-module blast radius.** Even when projects share no state, they share
code. Select a shared module to see which projects break if you change it.

**Any provider, not just GCP.** Classification has three tiers:

1. **Named rules** — GCP in most detail (Dataproc, Composer, Cloud SQL, Compute
   Engine, Cloud Load Balancing correctly split from Compute despite the shared
   `google_compute_` prefix), plus AWS and Azure.
2. **Keyword inference** for everything else, so a provider nobody anticipated
   still gets a real category: `snowflake_table` → database,
   `cloudflare_record` → network, `okta_app_oauth` → security.
3. **Provider name** as the label, prettified (`mongodbatlas` → MongoDB Atlas).

**Nothing is ever dropped.** An unrecognised resource is still a node with all
its dependencies; classification only affects the label, colour and filter.
References resolve across providers too — a `datadog_monitor` referencing a
`kubernetes_deployment` is an edge like any other. See
[`examples/mixed-providers`](examples/mixed-providers).

**Crowded levels stay readable.** Past 28 siblings a level collapses into one
bucket per service (`Cloud Storage (180)`), which you open like any other node;
toggle it off in the header. Inside a bucket, wide layers wrap into
sub-columns rather than one endless strip — 180 peer resources lay out in
3586×904px instead of 250×11860px — and fit-to-view never zooms below a
legible floor, so you pan instead of squinting.

**Scripts.** `.sh` / `.py` files are inventoried and linked to the *exact
declaration* that names them, not merely to the project:

```
module.dataproc.google_storage_bucket_object.init_script -> scripts/dataproc_init_action.sh
module.mig                                               -> scripts/vm_startup.sh
```

Paths are resolved relative to the module directory (`${path.module}` is
handled), falling back to a basename match only when unambiguous. A script
referenced from a shared module is linked once per project that uses it.
Scripts nothing references stay unlinked — often the interesting ones.

**The source itself.** Selecting anything shows the real HCL for that block —
syntax-highlighted, with a copy button and its `file:line`. Nested config
blocks are included, so a `google_dataproc_cluster` shows its `cluster_config`,
`master_config` and `initialization_action` as written. Snippets are
deduplicated across module instances: in a 5,880-node estate, 63 unique
snippets totalling 14 KB.

**Cross-project links.** `data "terraform_remote_state"` is resolved to the
producing project by matching backend `prefix`/`key`. Dormant if your projects
are independent; it lights up the moment someone adds one.

## Output formats

The scan **only reads** your Terraform tree — it never writes into it. Output
goes exactly where you point `-o`, and nowhere else:

```bash
tfgraph scan ./infra                        # -> ./tfgraph.html in the CWD
tfgraph scan ./infra -o graph.html          # interactive report
tfgraph scan ./infra -o graph.json          # the IR instead
tfgraph scan ./infra -o g.html --json g.json  # both
```

The JSON IR is the actual product; the HTML is one renderer over it. It is
versioned (`"schema": 1`) and every node carries `file:line`, so it also feeds
graph diffs in CI, policy checks, or an MCP server.

## In CI

Nothing to install, so publishing docs that cannot drift is three lines:

```yaml
- run: ./tfgraph-cli scan ./infra -o site/index.html
- uses: actions/upload-pages-artifact@v3
  with: { path: site }
```

## Scale

Measured on 20 copies of the bundled fixture — **5,880 nodes, 13,400 edges,
120 root projects, 460 `.tf` files**:

| | |
|---|---|
| scan | **0.5 s** |
| output | 3.7 MB (0.2 MB gzipped) |
| open in browser | 0.6 s |
| redraw a level | 51 ms |
| drill into a project | 85 ms |
| search all 5,880 nodes | 89 ms |

It stays fast because **drill-down never renders the whole graph**. At the top
level 460 nodes are drawn, not 5,880; inside a project, usually fewer than 20.
The full graph is in the file, but only the level you are looking at is on
screen.

## Limits, stated plainly

- **Static analysis only.** `count`/`for_each` are flagged, not expanded — one
  node per declaration, not per instance. Computed values are unknown.
- **Local module sources only.** Registry and git modules appear as a module
  call but are not followed, because their source is not in your tree.
- **Hand-written HCL reader**, not `hashicorp/hcl`. That is the price of zero
  dependencies. It handles comments, heredocs, interpolation and nested blocks,
  and reports anything it could not parse in the report's diagnostics panel —
  but check the diagnostics on first run against your real code.
- Terraform is never executed, so this shows **what your code says**, not what
  is deployed. For deployed reality see the Infragraph notes in
  [docs/landscape.md](docs/landscape.md#4a-infragraph-in-detail--and-why-it-isnt-this-projects-competitor).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

32 tests over two fixtures: `examples/gcp-estate` (6 root projects, 11 shared
modules nested three deep, 6 scripts) and `examples/mixed-providers` (GCP,
AWS, Kubernetes, Helm, Datadog and Cloudflare in one project).

## Documents

- [docs/pipeline.md](docs/pipeline.md) — **how a scan runs**: which file does
  what, in what order, with a flow diagram
- [docs/landscape.md](docs/landscape.md) — the market, measured tool by tool
- [docs/architecture.md](docs/architecture.md) — the design decisions
