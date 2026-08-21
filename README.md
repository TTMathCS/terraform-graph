# tfgraph

**Scan a tree of Terraform projects and get an interactive, drill-down dependency graph as a single self-contained HTML file.**

No `terraform init`. No providers. No cloud credentials. No `pip install`.
Python 3 and nothing else.

![Estate overview](docs/img/01-estate.png)

---

## Quick start

One command does everything — scan the code, report problems, write the report:

```bash
git clone https://github.com/TTMathCS/terraform-graph
cd terraform-graph

./tfgraph-cli /path/to/your/infra
```

```
scanned /path/to/your/infra
  6 projects, 49 resources, 11 shared modules, 21 module calls, 6 scripts, 297 dependencies

problems: 2 warning, 120 info

  10-network
    W TF100  [maintainability]  variable "env" is declared but never referenced
            10-network/variables.tf:11

  120 more below --severity warning

wrote tfgraph.html
```

Point it at several repositories and add `--open` if you want the browser to
come up:

```bash
./tfgraph-cli ~/src/net ~/src/data ~/src/app -o estate.html --open
```

There are focused subcommands too, for scripting and CI — `scan` (report only),
`check` (problems only, with exit codes), `list` (inventory only) — but you
never need them for everyday use.

Or install it properly — still no third-party dependencies:

```bash
pip install git+https://github.com/TTMathCS/terraform-graph
tfgraph scan ~/work/infra -o infra.html
```

Or symlink the launcher, if you would rather not install anything at all:

```bash
ln -s "$PWD/tfgraph-cli" ~/bin/tfgraph
```

Try it on the bundled fixture before pointing it at real code:

```bash
./tfgraph-cli scan examples/gcp-estate -o /tmp/estate.html
```

---

## Why this exists

Every other open-source Terraform visualiser works on **one root module at a
time**, and most need a working `terraform init` — which means the provider
registry, and usually cloud credentials. The landscape was
[measured tool by tool](docs/landscape.md#4b-measured-not-read-what-these-tools-actually-do),
not read off their READMEs:

| | runs without `init` | follows nested modules | crosses module boundaries | scans a whole tree |
|---|:---:|:---:|:---:|:---:|
| `terraform graph` | ✗ | ✓ | ✗ | ✗ |
| InfraMap | ✓ | ✗ | ✗ | ✗ |
| TerraVision | ✗ | ✓ | ✗ | ✗ |
| terraform-graph-beautifier | ✗ | ✓ | ✗ | ✗ |
| Rover (last release 2022) | ✗ | ✓ | ✗ | ✗ |
| **tfgraph** | **✓** | **✓** | **✓** | **✓** |

---

## What you get

### Estate → project → module → resource

Four levels, each a real dependency graph of that scope. Double-click to drill
in, `Esc` to come back up. Arrows point **at the dependency**.

The estate lays projects, shared modules and scripts out as peers — not as a
chain — because independent projects are not a pipeline:

![Estate overview](docs/img/01-estate.png)

Inside a project, select anything to isolate its dependencies. Everything
unrelated dims:

![Project level with a selection](docs/img/02-project.png)

### The actual Terraform source

The detail panel is not a summary. It shows the real HCL for the selected
block — syntax-highlighted, with its `file:line` and a copy button — then every
inbound and outbound dependency as a clickable list:

![Source panel](docs/img/03-source.png)

### Nested modules, to any depth

Modules are instantiated per project and addressed exactly the way Terraform
addresses them. A child module's children are just another level down:

![Nested module](docs/img/04-nested.png)

```
p:50-app-serving|module.mig.module.template.google_compute_instance_template.this
```

The same shared module used by two projects yields two independent instances.

### Dependencies survive module boundaries

This is the part nothing else does. A reference chain is not cut at a module
call — the child's `var.x` is wired to whatever the parent passed in, so a real
path exists from a nested resource to the sibling module that produced the
value:

```
module.lb.module.backend.google_compute_backend_service.this
  → module.lb.module.backend.var.health_check_id
  → module.lb.var.health_check_id
  → module.mig.output.health_check_id
  → module.mig.google_compute_health_check.this
```

### Shared-module blast radius

Even when projects share no state, they share code. Select a shared module to
see exactly which projects break if you change it:

![Blast radius](docs/img/05-blast-radius.png)

### Search, legend, themes

`/` focuses search; it matches names, paths and services across the whole
estate and jumps you straight there:

![Search](docs/img/07-search.png)

`legend` explains every colour and line style, generated from what your estate
actually contains:

![Legend](docs/img/06-legend.png)

Light, dark, or follow the system — the choice sticks:

![Dark theme](docs/img/08-dark.png)

### Crowded levels stay readable

Past 28 siblings, a level collapses into one bucket per service, which you open
like any other node. Toggle it off in the header:

![Grouping](docs/img/09-grouping.png)

Without this, 180 peer resources laid out as a single column 11,860px tall at
0.12 zoom — labels rendering at 1.4px. Inside a bucket, wide layers wrap into
sub-columns (3,586×904px for the same 180) and fit-to-view never zooms below a
legible floor.

---

## Finding problems, not just drawing them

Inherited an undocumented estate? `tfgraph check` reports what a previous owner
would have told you. Everything is decided statically, so it runs on a bare
checkout.

```bash
tfgraph check ~/src/*-infra
```

```
app
  E TF003  module "thing" does not pass required variable "needed"
          app/main.tf:53
  E TF005  module "gone" points at ./does-not-exist, which was not found
          app/main.tf:59
  W TF102  no backend block: state would be written locally
          app
  W TF106  1 value(s) in resource "admin" look like credentials
          app/main.tf:31

6 error, 9 warning, 9 info
```

Exit code is 1 if any **error** is found, `--strict` to fail on warnings too,
`--exit-zero` for advisory use. `--format json` for machines, `--rule TF003` to
focus, `--severity info` to see everything, `--list-rules` to print the lot.

The same findings appear in the HTML report, and they stay reachable after you
dismiss the dialog — a problem you closed is not a problem you lost:

- the **issues** button in the header, or `i`
- a coloured dot on any node in the graph or row in the tree that has findings
- a **Problems** section in the detail panel of the selected node
- clicking a finding jumps the graph to the node it concerns
- `#issues=1` on the report URL opens it directly

![Problems on a node](docs/img/11-node-problems.png)

Grouped by project and filterable by severity:

![Issues panel](docs/img/10-issues.png)

Findings carry two independent labels. **Severity** says how urgent, **category**
says what kind — so "tell me only the security problems" and "tell me only what
is actually broken" are different questions with different answers.

| Category | What it covers |
|---|---|
| **correctness** | Terraform would reject this, or it is already broken: undeclared `var`/`local`, required module argument not passed, unknown argument passed, missing module source, duplicate address, dependency cycle, missing script |
| **security** | hardcoded credential, `0.0.0.0/0`, granted to `allUsers`, `force_destroy = true`, `deletion_protection = false`, secret-looking input or output not marked `sensitive` |
| **maintainability** | unused variable/local, local state, unpinned provider / Terraform / remote module, provisioner used as an escape hatch, reusable module declaring its own provider, untyped variable, `count = length(...)` where `for_each` is safer, repeated literals, oversized file or module |
| **convention** | undocumented variable/output, variable typed `any`, resource named after its own type |

```bash
tfgraph check ./infra --category security      # only the security findings
tfgraph check ./infra --severity error         # only what is actually broken
tfgraph check ./infra --severity info          # everything, including advice
```

Severity drives the exit code: **error** fails the build, `--strict` fails on
warnings too. The categories are also filter chips in the report.

Default output shows errors and warnings; info is counted but hidden, because
in a legacy estate "no description" alone can be hundreds of lines.

---

## Security

The report embeds real Terraform source and is designed to be shared, so this
matters more than it first appears.

**Credentials are redacted by default.** Terraform files routinely contain
hardcoded passwords and tokens. Two independent rules run before any snippet is
stored:

- **by attribute name** — `password`, `secret`, `token`, `api_key`,
  `private_key`, `client_secret`, `connection_string` and friends
- **by value shape** — AWS (`AKIA…`), GitHub, GitLab, Slack, npm and Google API
  keys, JWTs, PEM private-key bodies, and `scheme://user:pass@host`

Names that merely *reference* a secret (`secret_id`, `kms_key_id`,
`secret_arn`) are deliberately left alone — redacting them would hide wiring
and protect nothing.

```
resource "google_sql_user" "admin" {
  name     = "admin"
  password = "<redacted by tfgraph>"
}
```

Redaction happens when the snippet is interned, so **the JSON IR is as safe as
the HTML**. The run prints how many redactions it made and the report shows a
banner, because a redacted snippet is not verbatim Terraform and readers should
know. `--no-redact` exists for a local, private report and prints a warning.

> **This reduces exposure; it is not a guarantee.** A credential with no
> telltale attribute name and no recognisable shape can still get through.
> Review a report before publishing it somewhere public.

The full threat model — what each limit is for, and what is deliberately *not*
defended against — is in [SECURITY.md](SECURITY.md).

**Hostile `.tf` content cannot execute — structurally.** The report contains
**no HTML-injection sinks at all**: no `innerHTML`, no `document.write`, no
`eval`. Every label, path and source token is emitted as a DOM text node, so
there is no HTML parser anywhere in the path from a `.tf` file to the screen.
A CI check and a unit test fail the build if a sink is reintroduced.

Driving a deliberately malicious fixture
(`</script><img src=x onerror=alert(1)>` as a resource name, through every
render path including the legend and search) in Chromium injects zero DOM
elements, raises no dialogs and logs no errors. The JSON payload is escaped so
it cannot terminate its own `<script>` block, and a hostile URL hash or a node
id of `__proto__` does not pollute `Object.prototype`.

**The scan is read-only and offline.** It reads `.tf` files and writes only to
the path you give `-o` — verified by checksumming a scanned tree across a run.
It never executes Terraform, never contacts a registry, and never opens a
network socket. `os.walk` does not follow symlinks, so a self-referential link
cannot loop and a link to `/etc` cannot escape the scan.

**Resilient to bad input.** Unreadable files and unlistable directories become
diagnostics rather than tracebacks; files over 8 MB are skipped with a note.
Every redaction pattern has bounded quantifiers after a 200 KB single line was
found to take 48 seconds — the same input now takes 0.003s.

---

## Several repositories, one report

Each Terraform project in its own repo, cloned next to unrelated folders? Name
the ones you want; everything else in the parent is ignored:

```bash
tfgraph scan ~/src/foundation ~/src/network ~/src/data-platform \
             ~/src/orchestration ~/src/databases ~/src/app-serving \
             -o estate.html
```

Or keep the list in a file, one argument per line:

```bash
printf 'scan\n%s\n-o\nestate.html\n' ~/src/*-infra > repos.txt
tfgraph @repos.txt
```

Node labels gain the repository name when you scan more than one, so two repos
that both contain `modules/network` stay distinguishable. `--exclude GLOB` is
repeatable:

```bash
tfgraph scan ~/src/*-infra --exclude '*/examples' --exclude '*/test-fixtures'
```

If a `module { source = "../shared/…" }` points outside everything you scanned,
the run says so rather than rendering a mysteriously empty module.

---

## Any provider, not just GCP

Classification has three tiers, and **nothing is ever dropped** — an
unrecognised resource is still a node with all its dependencies; classification
only affects the label, colour and filter.

1. **Named rules** — GCP in most detail (Dataproc, Composer, Cloud SQL, Compute
   Engine, and Cloud Load Balancing correctly split from Compute despite the
   shared `google_compute_` prefix), plus AWS and Azure.
2. **Keyword inference** for everything else, so a provider nobody anticipated
   still gets a real category: `snowflake_table` → database,
   `cloudflare_record` → network, `okta_app_oauth` → security.
3. **Provider name** as the label, prettified (`mongodbatlas` → MongoDB Atlas).

References resolve across providers too — a `datadog_monitor` referencing a
`kubernetes_deployment` is an edge like any other. See
[`examples/mixed-providers`](examples/mixed-providers).

---

## Scale

Measured on 5,880 nodes / 13,400 edges / 120 root projects / 460 `.tf` files:

| | |
|---|---|
| scan | **0.5 s** |
| output | 3.7 MB (0.2 MB gzipped) |
| open in browser | 0.6 s |
| redraw a level | 51 ms |
| drill into a project | 85 ms |
| search everything | 89 ms |

It stays fast because drill-down **never renders the whole graph**: 460 nodes
are drawn at the top level, not 5,880, and usually fewer than 20 inside a
project.

---

## Output

The scan **only reads** your Terraform tree. Output goes exactly where `-o`
points and nowhere else:

```bash
tfgraph scan ./infra                          # -> ./tfgraph.html
tfgraph scan ./infra -o graph.html            # the report
tfgraph scan ./infra -o graph.json            # the IR instead
tfgraph scan ./infra -o g.html --json g.json  # both
```

The JSON IR is the real product; the HTML is one renderer over it. It is
versioned (`"schema": 1`) and every node carries `file:line`, so it also feeds
graph diffs in CI, policy checks, or an MCP server.

### In CI

Nothing to install, so infrastructure docs that cannot drift are three lines:

```yaml
- run: ./tfgraph-cli scan ./infra -o site/index.html
- uses: actions/upload-pages-artifact@v3
  with: { path: site }
```

---

## Limits, stated plainly

- **Static analysis only.** `count` / `for_each` are flagged, not expanded —
  one node per declaration, not per instance. Computed values are unknown.
- **Local module sources only.** Registry and git modules appear as a module
  call but are not followed, because their source is not in your tree.
- **Hand-written HCL reader**, not `hashicorp/hcl` — the price of zero
  dependencies. It handles comments, heredocs, interpolation, single- and
  multi-line blocks, braces inside strings, CRLF, BOMs and non-UTF-8 bytes, and
  is fuzzed against 22 malformed inputs. Anything it cannot parse — including
  duplicate resource addresses — is reported in the diagnostics panel rather
  than silently dropped. Check diagnostics on your first real run.
- **`.tf.json` files are not read.** Only HCL syntax is parsed.
- **Root detection is a heuristic**: a directory with a `backend` or `provider`
  block that no other module imports. Run `tfgraph list` first and confirm the
  count matches what you expect.
- Terraform is never executed, so this shows **what your code says**, not what
  is deployed. For deployed reality see the
  [Infragraph notes](docs/landscape.md#4a-infragraph-in-detail--and-why-it-isnt-this-projects-competitor).

---

## Development

```bash
python3 -m unittest discover -s tests -v     # 78 tests, stdlib only
```

CI runs the suite on Python 3.9–3.13, scans both fixtures, installs the wheel
and runs the installed entry point, and fails the build if the report gains an
external URL, an HTML-injection sink appears, or a non-stdlib import creeps in.
Lint runs a **pinned** ruff against an **explicit** rule set in
`pyproject.toml` — an unpinned linter with implicit defaults made the build
depend on which rules ruff shipped that week.

| File | Responsibility |
|---|---|
| `tfgraph-cli` | self-locating launcher |
| `tfgraph/__main__.py` | CLI and orchestration |
| `tfgraph/hcl.py` | HCL lexer and block parser |
| `tfgraph/scan.py` | discovery, module instantiation, graph building |
| `tfgraph/services.py` | resource type → service and category |
| `tfgraph/redact.py` | credential stripping |
| `tfgraph/checks.py` | the health-check rules |
| `tfgraph/render.py` | 27 lines: inline the IR into the template |
| `tfgraph/template.html` | the entire UI |

Changing how the report looks or behaves means editing `template.html` and
nothing else.

**Docs**

- [docs/pipeline.md](docs/pipeline.md) — how a scan runs, stage by stage, with
  a flow diagram
- [docs/landscape.md](docs/landscape.md) — the market, measured tool by tool
- [docs/architecture.md](docs/architecture.md) — the design decisions
- [SECURITY.md](SECURITY.md) — threat model, and how to report a vulnerability

---

## Licence

[MIT](LICENSE).
