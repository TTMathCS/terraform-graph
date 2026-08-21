"""Discover Terraform root projects and shared modules, then build the graph.

The scanner never runs ``terraform``. It reads ``.tf`` files directly, so it
works on a bare checkout with no ``init``, no providers and no cloud
credentials.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field

from . import checks as _checks
from . import hcl
from .redact import redact
from .services import classify

TF_SKIP_DIRS = {".terraform", ".git", ".idea", ".vscode", "node_modules", "__pycache__", ".venv"}
SCRIPT_EXT = (".sh", ".bash", ".py", ".ps1")
MAX_MODULE_DEPTH = 12
MAX_SNIPPET_LINES = 80
# A .tf file larger than this is generated or corrupt; reading it would only
# blow memory. Skipped with a diagnostic rather than crashing the scan.
MAX_FILE_BYTES = 8 * 1024 * 1024


# --------------------------------------------------------------------------
# Module definitions (one per directory of .tf files)
# --------------------------------------------------------------------------

@dataclass
class ModuleCall:
    name: str
    source: str
    line: int
    end_line: int
    file: str
    body: str
    raw: str = ""
    resolved_dir: str | None = None
    count_expr: bool = False


@dataclass
class Decl:
    """A resource, data source, variable, output, local or provider block."""
    kind: str
    type: str
    name: str
    line: int
    end_line: int
    file: str
    body: str = ""
    raw: str = ""


@dataclass
class ModuleDef:
    dir: str
    decls: list[Decl] = field(default_factory=list)
    calls: list[ModuleCall] = field(default_factory=list)
    backend: dict = field(default_factory=dict)
    strings: list[tuple[str, int, str]] = field(default_factory=list)  # file, line, value
    errors: list[str] = field(default_factory=list)
    has_provider: bool = False
    has_backend: bool = False
    required_version: str | None = None
    # provider local name -> whether its entry carries a version constraint
    required_providers: dict = field(default_factory=dict)

    def strings_in(self, file: str, lo: int, hi: int) -> list[str]:
        """String literals declared inside one block's line span."""
        return [v for f, ln, v in self.strings if f == file and lo <= ln <= hi]

    def by(self, kind: str) -> list[Decl]:
        return [d for d in self.decls if d.kind == kind]

    def find(self, kind: str, type_: str, name: str) -> Decl | None:
        for d in self.decls:
            if d.kind == kind and d.type == type_ and d.name == name:
                return d
        return None


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _read_safe(path: str) -> tuple[str, str | None]:
    """Read a file, returning ``(text, error)`` instead of raising.

    One unreadable or absurdly large file must not abort a scan of thousands.
    """
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return "", f"{path}: cannot stat ({exc.strerror or exc})"
    if size > MAX_FILE_BYTES:
        return "", f"{path}: skipped, {size // 1024 // 1024} MB exceeds the {MAX_FILE_BYTES // 1024 // 1024} MB limit"
    try:
        return _read(path), None
    except OSError as exc:
        return "", f"{path}: cannot read ({exc.strerror or exc})"


def _literal_attr(block: hcl.Block, src: str, name: str) -> str | None:
    """Pull a simple ``name = "value"`` out of *block*'s own body.

    Scans the cleaned body - where comments and string contents are blanked but
    byte offsets are preserved - so braces inside strings cannot confuse the
    depth count, then reads the literal back out of the original source at the
    same offset. Depth 0 only, so a nested block's attribute is never mistaken
    for the block's own.

    Anchoring on line starts (the previous approach) silently lost the value of
    any single-line block such as ``module "m" { source = "./m" }``, which took
    the module's entire subtree with it.
    """
    pat = re.compile(r"[{}]|(?<![\w.\-])" + re.escape(name) + r"\s*=")
    depth = 0
    for m in pat.finditer(block.body):
        tok = m.group(0)
        if tok == "{":
            depth += 1
        elif tok == "}":
            depth -= 1
        elif depth == 0:
            tail = src[block.body_offset + m.end():]
            lit = re.match(r"\s*\"([^\"\n]*)\"", tail)
            if lit:
                return lit.group(1)
    return None


def parse_dir(d: str) -> ModuleDef:
    md = ModuleDef(dir=d)
    try:
        entries = sorted(os.listdir(d))
    except OSError as exc:
        md.errors.append(f"{d}: cannot list directory ({exc.strerror or exc})")
        return md
    for fn in entries:
        if not fn.endswith(".tf"):
            continue
        path = os.path.join(d, fn)
        src, err = _read_safe(path)
        if err:
            md.errors.append(err)
            continue
        pf = hcl.parse(path, src)
        md.errors += [f"{path}: {e}" for e in pf.errors]
        md.strings += [(path, ln, val) for ln, val in pf.strings]
        src_lines = src.splitlines()

        for b in pf.blocks:
            raw = "\n".join(src_lines[b.line - 1: b.end_line])
            seen_here = {(d.kind, d.type, d.name) for d in md.decls}
            if b.type in ("resource", "data") and len(b.labels) >= 2:
                key = (b.type, b.labels[0], b.labels[1])
                if key in seen_here:
                    md.errors.append(
                        f"{path}:{b.line}: duplicate {b.type} "
                        f'"{b.labels[0]}" "{b.labels[1]}" - Terraform would reject this; '
                        f"only the first declaration is graphed")
            if b.type == "resource" and len(b.labels) >= 2:
                md.decls.append(Decl("resource", b.labels[0], b.labels[1], b.line, b.end_line, path, b.body, raw))
            elif b.type == "data" and len(b.labels) >= 2:
                md.decls.append(Decl("data", b.labels[0], b.labels[1], b.line, b.end_line, path, b.body, raw))
            elif b.type == "variable" and b.labels:
                md.decls.append(Decl("variable", "", b.labels[0], b.line, b.end_line, path, b.body, raw))
            elif b.type == "output" and b.labels:
                md.decls.append(Decl("output", "", b.labels[0], b.line, b.end_line, path, b.body, raw))
            elif b.type == "locals":
                # depth-0 only: `locals { labels = { env = ... } }` declares
                # one local, not one per key of the map it is assigned.
                for attr in sorted(hcl.top_level_attrs(b.body)):
                    md.decls.append(Decl("local", "", attr, b.line, b.end_line, path, b.body, raw))
            elif b.type == "provider" and b.labels:
                md.has_provider = True
                md.decls.append(Decl("provider", "", b.labels[0], b.line, b.end_line, path, b.body, raw))
            elif b.type == "module" and b.labels:
                source = _literal_attr(b, src, "source") or ""
                md.calls.append(ModuleCall(
                    name=b.labels[0], source=source, line=b.line, end_line=b.end_line,
                    file=path, body=b.body, raw=raw,
                    count_expr=bool(re.search(r"^\s*(count|for_each)\s*=", b.body, re.MULTILINE)),
                ))
            elif b.type == "terraform":
                md.required_version = _literal_attr(b, src, "required_version")
                for c in b.children:
                    if c.type == "required_providers":
                        for prov, expr in hcl.attr_exprs(c.body):
                            md.required_providers[prov] = "version" in expr
                    if c.type == "backend" and c.labels:
                        md.has_backend = True
                        md.backend = {
                            "type": c.labels[0],
                            "bucket": _literal_attr(c, src, "bucket"),
                            "prefix": _literal_attr(c, src, "prefix"),
                            "key": _literal_attr(c, src, "key"),
                            "line": c.line,
                            "file": path,
                        }
    return md


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------

def label_roots(paths: list[str]) -> list[tuple[str, str]]:
    """Pair each scanned path with a display label.

    With several repositories the label is the directory name, so nodes read
    ``payments-infra/10-network``. Where two repositories share a name, the
    parent directory disambiguates them.
    """
    norm = [os.path.normpath(os.path.abspath(p)) for p in paths]
    names = [os.path.basename(p) or p for p in norm]
    out = []
    for path, name in zip(norm, names):
        label = name
        if names.count(name) > 1:
            label = os.path.join(os.path.basename(os.path.dirname(path)), name).replace(os.sep, "/")
        out.append((path, label))
    return out


def discover(paths, exclude: list[str] | None = None):
    """Return (module defs by dir, root project dirs, script paths).

    *paths* may be a single directory or a list of them, so six unrelated
    repositories can be scanned into one estate without dragging in whatever
    else shares their parent directory.
    """
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    exclude = exclude or []
    defs: dict[str, ModuleDef] = {}
    scripts: list[str] = []

    def skipped(path: str) -> bool:
        return any(fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(os.path.basename(path), pat)
                   for pat in exclude)

    for raw_root in paths:
        root = os.path.normpath(os.path.abspath(raw_root))
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames
                           if d not in TF_SKIP_DIRS and not d.startswith(".")
                           and not skipped(os.path.join(dirpath, d))]
            if skipped(dirpath):
                continue
            if any(f.endswith(".tf") for f in filenames):
                defs[os.path.normpath(dirpath)] = parse_dir(dirpath)
            scripts += [
                os.path.normpath(os.path.join(dirpath, f))
                for f in filenames if f.endswith(SCRIPT_EXT)
            ]

    # Resolve local module sources; anything targeted is a shared module.
    targeted: set[str] = set()
    for d, md in defs.items():
        for call in md.calls:
            if call.source.startswith(("./", "../")):
                cand = os.path.normpath(os.path.join(d, call.source))
                if cand in defs:
                    call.resolved_dir = cand
                    targeted.add(cand)

    roots = [d for d, md in defs.items() if (md.has_backend or md.has_provider) and d not in targeted]
    if not roots:  # fall back: top-level dirs holding .tf that nothing imports
        roots = [d for d in defs if d not in targeted]
    return defs, sorted(roots), sorted(set(scripts))


# --------------------------------------------------------------------------
# Graph construction
# --------------------------------------------------------------------------

class GraphBuilder:
    def __init__(self, scanned: list[tuple[str, str]], defs: dict[str, ModuleDef],
                 roots: list[str], scripts: list[str], redact_secrets: bool = True):
        # longest path first, so a nested scan target wins over its parent
        self.scanned = sorted(scanned, key=lambda rp: -len(rp[0]))
        self.multi = len(scanned) > 1
        self.root = self.scanned[0][0] if self.scanned else "."
        self.defs = defs
        self.roots = roots
        self.scripts = scripts
        self.nodes: dict[str, dict] = {}
        self.sources: list[str] = []
        self._source_ix: dict[str, int] = {}
        self.redact_secrets = redact_secrets
        self.redactions = 0
        self.edges: list[dict] = []
        self._edge_seen: set[tuple] = set()
        self.known_types = {d.type for md in defs.values() for d in md.by("resource")} | \
                           {d.type for md in defs.values() for d in md.by("data")}
        self.script_set = set(scripts)
        self.script_by_name: dict[str, list[str]] = {}
        for sc in scripts:
            self.script_by_name.setdefault(os.path.basename(sc), []).append(sc)
        # backend key -> project id, for remote-state resolution
        self.backend_index: dict[str, str] = {}
        self._findings: list = []

    # -- helpers ----------------------------------------------------------
    def rel(self, p: str) -> str:
        """Path for display: repo-relative, prefixed by the repo when several
        were scanned so identically-named directories stay distinguishable."""
        p = os.path.normpath(os.path.abspath(p))
        for root, label in self.scanned:
            if p == root or p.startswith(root + os.sep):
                inner = os.path.relpath(p, root).replace(os.sep, "/")
                if inner == ".":
                    return label      # the scanned directory itself, not "."
                return inner if not self.multi else f"{label}/{inner}"
        return os.path.basename(p)

    def intern_source(self, raw: str) -> int | None:
        """Store one HCL snippet once, however many instances reference it.

        Credentials are stripped here rather than at render time, so the JSON
        IR is as safe to share as the HTML.
        """
        if not raw:
            return None
        if self.redact_secrets:
            raw, n = redact(raw)
            self.redactions += n
        lines = raw.splitlines()
        if len(lines) > MAX_SNIPPET_LINES:
            hidden = len(lines) - MAX_SNIPPET_LINES
            lines = [*lines[:MAX_SNIPPET_LINES], f"... {hidden} more lines"]
        text = "\n".join(lines)
        ix = self._source_ix.get(text)
        if ix is None:
            ix = len(self.sources)
            self._source_ix[text] = ix
            self.sources.append(text)
        return ix

    def add_node(self, nid: str, **kw) -> str:
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, **kw}
        return nid

    def add_edge(self, src: str, dst: str, kind: str, **kw) -> None:
        if src == dst or src not in self.nodes or dst not in self.nodes:
            return
        key = (src, dst, kind)
        if key in self._edge_seen:
            return
        self._edge_seen.add(key)
        self.edges.append({"source": src, "target": dst, "kind": kind, **kw})

    def resolve_script(self, value: str, mdir: str) -> str | None:
        """Map a string literal to a script on disk, or None.

        Tries the literal as a path relative to the module directory first
        (after stripping ``${path.module}`` / ``${path.root}`` prefixes), then
        falls back to a basename match, but only when that name is unambiguous.
        """
        v = value.strip().strip("\"'")
        if not v.endswith(SCRIPT_EXT):
            return None
        cleaned = re.sub(r"\$\{\s*path\.(module|root|cwd)\s*\}/?", "", v).lstrip("/")
        for base in (mdir, self.root):
            cand = os.path.normpath(os.path.join(base, cleaned))
            if cand in self.script_set:
                return cand
        name = os.path.basename(cleaned)
        hits = self.script_by_name.get(name, [])
        return hits[0] if len(hits) == 1 else None

    # -- build -------------------------------------------------------------
    @property
    def unresolved(self) -> list[str]:
        """Local module sources that point outside every scanned path."""
        out = set()
        for md in self.defs.values():
            for call in md.calls:
                if call.source.startswith(("./", "../")) and not call.resolved_dir:
                    out.add(f"{self.rel(call.file)}:{call.line}  module \"{call.name}\" "
                            f"-> {call.source}")
        return sorted(out)

    def build(self) -> dict:
        for sc in self.scripts:
            self.add_node(f"s:{self.rel(sc)}", kind="script", label=os.path.basename(sc),
                          path=self.rel(sc), ext=os.path.splitext(sc)[1].lstrip("."))
        self._add_module_defs()
        for rd in self.roots:
            self._add_project(rd)
        self._link_remote_state()
        self._findings = _checks.run(
            self.defs, set(self.roots), self.scripts,
            {"nodes": list(self.nodes.values()), "edges": self.edges}, self.rel)
        return {
            "schema": 1,
            "root": self.root,
            "scanned": [{"path": r, "label": lbl} for r, lbl in self.scanned],
            "nodes": list(self.nodes.values()),
            "sources": self.sources,
            "edges": self.edges,
            "diagnostics": sorted({e for md in self.defs.values() for e in md.errors}),
            "unresolved_modules": self.unresolved,
            "findings": [f.as_dict() for f in self._findings],
            "redactions": self.redactions,
            "redacted": self.redact_secrets,
        }

    def _add_module_defs(self) -> None:
        """Node per shared-module *directory*, for the reuse/blast-radius view."""
        for d, md in self.defs.items():
            if d in self.roots:
                continue
            self.add_node(
                f"m:{self.rel(d)}", kind="moduledef", label=self.rel(d).split("/")[-1],
                path=self.rel(d), resources=len(md.by("resource")),
                inputs=len(md.by("variable")), outputs=len(md.by("output")),
                submodules=len(md.calls),
            )

    def _add_project(self, rdir: str) -> None:
        md = self.defs[rdir]
        name = self.rel(rdir)
        pid = f"p:{name}"
        be = md.backend
        self.add_node(
            pid, kind="project", label=name.split("/")[-1], path=name,
            backend=be.get("type"), backend_key=be.get("prefix") or be.get("key"),
            file=self.rel(be["file"]) + f":{be['line']}" if be else None,
        )
        key = be.get("prefix") or be.get("key")
        if key:
            self.backend_index[key.strip("/")] = pid
        self._instantiate(pid, rdir, "", pid, 0)

    def _instantiate(self, pid: str, mdir: str, prefix: str, parent_id: str, depth: int) -> None:
        """Create instance nodes for one module invocation, then recurse."""
        if depth > MAX_MODULE_DEPTH:
            return
        md = self.defs[mdir]

        def nid(addr: str) -> str:
            return f"{pid}|{prefix}{addr}" if prefix else f"{pid}|{addr}"

        # declarations -----------------------------------------------------
        for d in md.decls:
            if d.kind == "resource":
                svc, cat = classify(d.type)
                addr = f"{d.type}.{d.name}"
                n = self.add_node(nid(addr), kind="resource", label=f"{d.type}.{d.name}",
                                  rtype=d.type, rname=d.name, service=svc, category=cat,
                                  project=pid, module=parent_id, src=self.intern_source(d.raw),
                                  file=f"{self.rel(d.file)}:{d.line}")
            elif d.kind == "data":
                svc, cat = classify(d.type)
                addr = f"data.{d.type}.{d.name}"
                n = self.add_node(nid(addr), kind="data", label=f"data.{d.type}.{d.name}",
                                  rtype=d.type, rname=d.name, service=svc, category=cat,
                                  project=pid, module=parent_id, src=self.intern_source(d.raw),
                                  file=f"{self.rel(d.file)}:{d.line}")
            elif d.kind in ("variable", "output", "local"):
                addr = f"{d.kind if d.kind != 'variable' else 'var'}.{d.name}"
                n = self.add_node(nid(addr), kind=d.kind, label=addr, project=pid,
                                  module=parent_id, file=f"{self.rel(d.file)}:{d.line}")
            else:
                continue
            self.add_edge(parent_id, n, "contains")

        # scripts named inside a declaration -----------------------------
        for d in md.decls:
            if d.kind not in ("resource", "data", "local", "output"):
                continue
            addr = (f"{d.type}.{d.name}" if d.kind == "resource" else
                    f"data.{d.type}.{d.name}" if d.kind == "data" else
                    f"{'output' if d.kind == 'output' else 'local'}.{d.name}")
            for val in md.strings_in(d.file, d.line, d.end_line):
                hit = self.resolve_script(val, mdir)
                if hit:
                    self.add_edge(nid(addr), f"s:{self.rel(hit)}", "runs")

        # module calls -------------------------------------------------------
        for call in md.calls:
            addr = f"module.{call.name}"
            mid = self.add_node(
                nid(addr), kind="module", label=call.name, source=call.source,
                project=pid, module=parent_id, repeated=call.count_expr,
                src=self.intern_source(call.raw),
                moduledef=f"m:{self.rel(call.resolved_dir)}" if call.resolved_dir else None,
                file=f"{self.rel(call.file)}:{call.line}",
            )
            self.add_edge(parent_id, mid, "contains")
            for val in md.strings_in(call.file, call.line, call.end_line):
                hit = self.resolve_script(val, mdir)
                if hit:
                    self.add_edge(mid, f"s:{self.rel(hit)}", "runs")
            if call.resolved_dir:
                self.add_edge(f"m:{self.rel(call.resolved_dir)}", mid, "instantiates")

        # references ---------------------------------------------------------
        for d in md.decls:
            if d.kind not in ("resource", "data", "output", "local"):
                continue
            if d.kind == "resource":
                src_addr = f"{d.type}.{d.name}"
            elif d.kind == "data":
                src_addr = f"data.{d.type}.{d.name}"
            else:
                src_addr = f"{'output' if d.kind == 'output' else 'local'}.{d.name}"
            self._wire(pid, md, nid, nid(src_addr), body=d.body, kind="ref")

        for call in md.calls:
            self._wire(pid, md, nid, nid(f"module.{call.name}"), body=call.body, kind="input")

        # recurse -------------------------------------------------------------
        for call in md.calls:
            if not call.resolved_dir:
                continue
            child_prefix = f"{prefix}module.{call.name}."
            self._instantiate(pid, call.resolved_dir, child_prefix,
                              nid(f"module.{call.name}"), depth + 1)
            # Bridge the module boundary: the child's var.<arg> depends on
            # whatever the parent's argument expression referenced. Without
            # this, dependency chains dead-end at every module call.
            for arg, expr in hcl.attr_exprs(call.body):
                if arg in ("source", "version", "count", "for_each", "providers", "depends_on"):
                    continue
                child_var = f"{pid}|{child_prefix}var.{arg}"
                if child_var not in self.nodes:
                    continue
                self._wire(pid, md, nid, child_var, body=expr, kind="input")

    def _wire(self, pid: str, md: ModuleDef, nid, src_id: str, *, body: str, kind: str) -> None:
        """Turn traversals in *body* into edges leaving *src_id*."""
        for root, parts in hcl.traversals(body, self.known_types):
            target = None
            if root == "var" and parts:
                target = nid(f"var.{parts[0]}")
            elif root == "local" and parts:
                target = nid(f"local.{parts[0]}")
            elif root == "module" and parts:
                child = f"module.{parts[0]}"
                out = nid(f"{child}.output.{parts[1]}") if len(parts) > 1 else None
                target = out if out in self.nodes else nid(child)
            elif root == "data" and len(parts) >= 2:
                target = nid(f"data.{parts[0]}.{parts[1]}")
            elif root in hcl.SCOPES:
                continue
            elif parts and md.find("resource", root, parts[0]):
                target = nid(f"{root}.{parts[0]}")
            if target:
                self.add_edge(src_id, target, kind)

        for m in re.finditer(r"depends_on\s*=\s*\[([^\]]*)\]", body):
            for root, parts in hcl.traversals(m.group(1), self.known_types):
                if root == "module" and parts:
                    self.add_edge(src_id, nid(f"module.{parts[0]}"), "depends_on")
                elif parts and md.find("resource", root, parts[0]):
                    self.add_edge(src_id, nid(f"{root}.{parts[0]}"), "depends_on")

    def _link_remote_state(self) -> None:
        """Resolve data.terraform_remote_state.<x> to the producing project.

        No-op for estates whose projects are independent; it lights up the
        moment someone adds a remote-state block.
        """
        for n in list(self.nodes.values()):
            if n.get("kind") != "data" or n.get("rtype") != "terraform_remote_state":
                continue
            pid = n["project"]
            rdir = self.roots[[f"p:{self.rel(r)}" for r in self.roots].index(pid)]
            md = self.defs[rdir]
            decl = md.find("data", "terraform_remote_state", n["rname"])
            if not decl:
                continue
            raw, err = _read_safe(decl.file)
            if err:
                continue
            block = raw[raw.find(f'"{n["rname"]}"'):]
            m = re.search(r"(prefix|key)\s*=\s*\"([^\"]+)\"", block)
            if not m:
                continue
            producer = self.backend_index.get(m.group(2).strip("/"))
            if producer and producer != pid:
                self.add_edge(pid, producer, "remote_state", via=n["rname"])
                self.add_edge(n["id"], producer, "remote_state", via=n["rname"])

def build(paths, exclude: list[str] | None = None, redact_secrets: bool = True) -> dict:
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    defs, roots, scripts = discover(paths, exclude)
    return GraphBuilder(label_roots(paths), defs, roots, scripts, redact_secrets).build()
