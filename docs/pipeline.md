# How a scan runs, step by step

One command, five stages, one output file. Every function below was confirmed
by tracing a real run over `examples/gcp-estate`; line numbers are live links
into the source.

```bash
tfgraph scan ./infra -o infra.html
```

## The whole pipeline

```mermaid
flowchart TD
    A["<b>tfgraph-cli</b><br/>self-locating launcher"] --> B["<b>__main__.py</b> · main()<br/>parse argv"]
    B --> C["<b>__main__.py</b> · _cmd_scan()<br/>orchestrates everything"]
    C --> D["<b>scan.py</b> · build()"]

    D --> E["<b>1. DISCOVER</b><br/>scan.py · discover()<br/>walk the tree, classify dirs"]
    E --> F["<b>2. PARSE</b><br/>scan.py · parse_dir()<br/>one ModuleDef per directory"]
    F --> G["<b>hcl.py</b> · parse() → scan()<br/>blank comments + strings,<br/>keep byte offsets"]
    G --> H["<b>hcl.py</b> · _parse_blocks()<br/>blocks, labels, line spans"]

    H --> I["<b>3. BUILD</b><br/>scan.py · GraphBuilder"]
    I --> J["_add_module_defs()<br/>one node per shared module dir"]
    J --> K["_add_project() → _instantiate()<br/>recurse the module tree"]
    K --> L["<b>services.py</b> · classify()<br/>type → service + category"]
    K --> M["_wire() → <b>hcl.py</b> · traversals()<br/>references become edges"]
    K --> N["resolve_script()<br/>attach .sh / .py files"]
    K -.->|"child module"| K

    M --> O["<b>4. LINK</b><br/>_link_remote_state()<br/>cross-project edges"]
    O --> P["<b>graph dict</b><br/>nodes + edges + diagnostics"]

    P --> Q["<b>5. RENDER</b><br/>render.py · render()<br/>inline JSON into template.html"]
    Q --> R["<b>infra.html</b><br/>one self-contained file"]
    P -.->|"--json"| S["<b>infra.json</b><br/>the IR"]
```

## Stage by stage

### 0. Entry — `tfgraph-cli` → [`__main__.py:82`](../tfgraph/__main__.py)

`tfgraph-cli` resolves its own real path (following symlinks) and puts the repo
on `sys.path`, so the tool works from any working directory. It then calls
`main()`, which parses argv and dispatches to `_cmd_scan`
([`__main__.py:15`](../tfgraph/__main__.py)) or `_cmd_list`.

`_cmd_scan` is the only orchestrator. Everything below is called from it.

### 1. Discover — [`scan.py`](../tfgraph/scan.py) `discover()`

Walks **each scanned path** once, skipping `.terraform`, `.git`, `node_modules`
and friends, plus anything matching `--exclude`. Several paths can be given, so
six repositories sitting among unrelated folders become one estate without
their neighbours coming along; `label_roots()` then prefixes node paths with
the repository name so same-named directories stay distinct.

- Every directory holding at least one `.tf` becomes a **module definition**.
- Every `.sh` / `.bash` / `.py` / `.ps1` is recorded as a **script**.
- Each `module "x" { source = "../y" }` with a *local* path is resolved; the
  directory it points at is marked as **targeted**.

Classification then falls out of two facts:

| | Rule |
|---|---|
| **root project** | declares a `backend` or `provider` block **and** is not targeted by any other module |
| **shared module** | targeted by at least one `module` block |

If that finds nothing (an estate with no backends anywhere), it falls back to
"every directory nothing imports". **This heuristic is the thing to sanity-check
first** — run `tfgraph list` before `scan`.

### 2. Parse — [`scan.py:86`](../tfgraph/scan.py) `parse_dir()` → [`hcl.py:238`](../tfgraph/hcl.py) `parse()`

Per directory, every `.tf` goes through two passes.

**Pass A — lexing** ([`hcl.py:72`](../tfgraph/hcl.py) `scan()`). Produces a
"cleaned" copy of the source, the same length as the original, in which

- `#`, `//` and `/* */` comments are blanked,
- string literal *text* is blanked, but `${...}` interiors survive — that is
  where references hide,
- heredoc bodies are blanked under the same rule.

Byte offsets are preserved deliberately: it keeps `file:line` exact, and lets
block labels be recovered from the original source at the same offsets (the
lexer blanks them along with every other string).

Every string literal is kept separately, with its line number — that is what
script detection later reads.

**Pass B — structure** ([`hcl.py:210`](../tfgraph/hcl.py) `_parse_blocks()`).
Brace-matches over the cleaned text to find blocks recursively, recording type,
labels, and the **line span** of each block.

The result is one `ModuleDef` per directory: resources, data sources,
variables, outputs, locals, module calls, the backend config, and every string
literal.

### 3. Build — [`scan.py:231`](../tfgraph/scan.py) `GraphBuilder.build()`

Three steps, in order:

**a. Shared-module nodes** (`_add_module_defs`). One node per shared-module
*directory* — this is what powers the blast-radius view.

**b. Instantiate** (`_add_project` → `_instantiate`). For each root project,
walk the module call tree **recursively**, creating a node per object with a
Terraform-style address:

```
p:50-app-serving|module.mig.module.template.google_compute_instance_template.this
```

The same shared module used by two projects yields two independent instances.
Depth is capped at `MAX_MODULE_DEPTH = 12` so a cyclic source can't hang it.

Inside each instance, in order:

1. declarations become nodes; `services.py` `classify()` assigns service + category
2. string literals in each block's line span go to `resolve_script()` — a
   script reference attaches to *that* resource, not to the project
3. `_wire()` turns references into edges
4. recurse into child modules
5. **bridge the boundary**: for each module argument, the child's `var.<name>`
   is wired to whatever the parent's expression referenced

Step 5 is what keeps a dependency chain intact across module calls:

```
module.lb.module.backend.google_compute_backend_service.this
  -> module.lb.module.backend.var.health_check_id
  -> module.lb.var.health_check_id
  -> module.mig.output.health_check_id
  -> module.mig.google_compute_health_check.this
```

**c. `_wire()`** ([`scan.py:369`](../tfgraph/scan.py)) calls
[`hcl.py:262`](../tfgraph/hcl.py) `traversals()`, which pulls reference chains
out of an expression — `var.x`, `local.y`, `module.m.out`, `data.t.n`,
`google_compute_network.this.id` — and resolves each to a node in the current
module scope. `depends_on` is handled separately as its own edge kind.

### 4. Link — [`scan.py:398`](../tfgraph/scan.py) `_link_remote_state()`

Matches each `data "terraform_remote_state"` block's `prefix` / `key` against
the backend config of every project, and draws a cross-project edge when it
finds the producer. **A no-op for independent estates** — it lights up only
when someone adds a remote-state block.

The output of stage 4 is a plain dict:

```json
{"schema": 1, "root": "...", "nodes": [...], "edges": [...], "diagnostics": [...]}
```

This is the actual product. Everything downstream is a renderer over it.

### 5. Render — [`render.py:24`](../tfgraph/render.py) `render()`

JSON-encodes the graph, escapes `</` so the payload cannot break out of its
`<script>` tag, and substitutes it into
[`tfgraph/template.html`](../tfgraph/template.html) — 656 lines of HTML, CSS
and hand-written SVG JavaScript in a real `.html` file, so editors highlight
and lint it. `render.py` itself is 27 lines and does nothing else.

No CDN, no framework, no build step. The browser does the layout at open time.

## What is written where

| | |
|---|---|
| **reads** | the Terraform tree — never modified, verified by checksum across a run |
| **writes** | only the path given to `-o` (default `tfgraph.html` in the CWD) |
| **also writes** | the IR, only if `--json` is passed |

## Node and edge kinds

| Node | Meaning |
|---|---|
| `project` | a root module |
| `moduledef` | a shared-module *directory* |
| `module` | a module *call* (one instance) |
| `resource`, `data` | a declaration inside some instance |
| `variable`, `output`, `local` | plumbing — in the graph, hidden from the canvas |
| `script` | a `.sh` / `.py` file |
| `group` | a synthetic service bucket, created in the browser when a level exceeds 28 siblings |

| Edge | Meaning |
|---|---|
| `contains` | hierarchy; drives drill-down, never drawn as a dependency |
| `ref` | one object references another |
| `input` | a module argument, incl. the child `var` bridge |
| `depends_on` | explicit `depends_on` |
| `instantiates` | shared-module directory → a call site |
| `runs` | a declaration → the script it names |
| `remote_state` | cross-project, via `terraform_remote_state` |

The canvas shows one level at a time and **aggregates** edges upward: an edge
between two deep resources appears at project level as one edge between their
projects, labelled with a count. That is why hiding `variable`/`output` keeps
the picture honest — their edges are rolled into the module-to-module edge.
