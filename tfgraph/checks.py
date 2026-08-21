"""Static health checks over a scanned estate.

Aimed at code you inherited: the questions you would ask a previous owner if
one existed. Everything here is decidable without running Terraform, so it
works on a bare checkout with no credentials.

Each rule has a stable id so findings can be suppressed or tracked over time.
Severity means:

``error``    Terraform would reject this, or it is already broken.
``warning``  Works today, but is a real risk or a maintenance trap.
``info``     Worth knowing when picking up unfamiliar code.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field

from . import hcl
from .redact import redact

SEVERITIES = ("error", "warning", "info")

# Registry of every rule, so `tfgraph check --list` can explain itself and the
# report can group findings without hard-coding titles in two places.
CATEGORIES = ("correctness", "security", "maintainability", "convention")

# rule id -> (severity, category, title)
RULES: dict[str, tuple[str, str, str]] = {
    # ---- correctness: Terraform would reject this, or it is already broken
    "TF001": ("error", "correctness", "reference to an undeclared variable"),
    "TF002": ("error", "correctness", "reference to an undeclared local"),
    "TF003": ("error", "correctness", "required module argument not passed"),
    "TF004": ("error", "correctness", "unknown argument passed to module"),
    "TF005": ("error", "correctness", "local module source does not exist"),
    "TF006": ("error", "correctness", "duplicate resource or data address"),
    "TF007": ("error", "correctness", "dependency cycle"),
    "TF008": ("error", "correctness", "referenced script file is missing"),
    # ---- security
    "TF106": ("warning", "security", "possible hardcoded credential"),
    "TF108": ("warning", "security", "rule open to the whole internet"),
    "TF110": ("warning", "security", "force_destroy is enabled"),
    "TF111": ("warning", "security", "deletion protection is disabled"),
    "TF112": ("error", "security", "resource is granted to allUsers"),
    "TF302": ("warning", "security", "secret-looking input is not marked sensitive"),
    "TF303": ("warning", "security", "secret-looking output is not marked sensitive"),
    # ---- maintainability: works, but will cost you later
    "TF100": ("warning", "maintainability", "declared variable is never used"),
    "TF101": ("warning", "maintainability", "declared local is never used"),
    "TF102": ("warning", "maintainability", "no backend configured - state is local"),
    "TF103": ("warning", "maintainability", "provider version is not constrained"),
    "TF104": ("warning", "maintainability", "no required_version for Terraform itself"),
    "TF105": ("warning", "maintainability", "remote module source is not pinned"),
    "TF109": ("warning", "maintainability", "provisioner used as an escape hatch"),
    "TF113": ("warning", "maintainability", "shared module declares its own provider"),
    "TF300": ("warning", "maintainability", "input variable has no type"),
    "TF307": ("warning", "maintainability", "count over a list where for_each is safer"),
    "TF308": ("info", "maintainability", "same literal repeated - extract it"),
    "TF107": ("info", "maintainability", "resource has no dependencies in either direction"),
    "TF200": ("info", "maintainability", "shared module is never instantiated"),
    "TF201": ("info", "maintainability", "script is never referenced from Terraform"),
    "TF304": ("info", "maintainability", "module takes a lot of inputs"),
    "TF305": ("info", "maintainability", "file is very large"),
    # ---- convention: house style and self-documentation
    "TF202": ("info", "convention", "input variable has no description"),
    "TF203": ("info", "convention", "output has no description"),
    "TF301": ("info", "convention", "input variable is typed any"),
    "TF309": ("info", "convention", "resource name repeats its type"),
}


@dataclass
class Finding:
    rule: str
    severity: str
    category: str
    title: str
    detail: str
    where: str                      # file:line, or a logical location
    scope: str = ""                 # project / module the finding sits in
    tags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _f(rule: str, detail: str, where: str, scope: str = "") -> Finding:
    sev, cat, title = RULES[rule]
    return Finding(rule=rule, severity=sev, category=cat, title=title,
                   detail=detail, where=where, scope=scope)


# --------------------------------------------------------------------------
# per-directory checks: things decidable from one module's own source
# --------------------------------------------------------------------------

_OPEN_CIDR = re.compile(r'"(?:0\.0\.0\.0/0|::/0)"')
_SECRETISH = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|private[_-]?key|credential|"
    r"passphrase|client[_-]?secret|access[_-]?key)", re.IGNORECASE)
_SECRET_REFERENCE = re.compile(
    r"(_id|_ids|_name|_names|_arn|_arns|_version|_uri|_url|_ref)$", re.IGNORECASE)
_PUBLIC_PRINCIPAL = re.compile(r'"(allUsers|allAuthenticatedUsers)"')
_COUNT_OVER_LIST = re.compile(r"^\s*count\s*=\s*length\s*\(", re.MULTILINE)
_PROVISIONER = re.compile(r'provisioner\s+"(local-exec|remote-exec)"')
MANY_INPUTS = 15
BIG_FILE_LINES = 400
REPEATED_LITERAL_MIN = 3
_PINNED_SOURCE = re.compile(r"(\?(ref|rev)=|//.*\?|^[^/]+/[^/]+/[^/]+$)")


def _module_checks(md, rel, known_scripts: set[str]) -> list[Finding]:
    out: list[Finding] = []
    where = rel

    declared_vars = {d.name for d in md.by("variable")}
    declared_locals = {d.name for d in md.by("local")}
    used_vars: set[str] = set()
    used_locals: set[str] = set()

    bodies = [(d.file, d.line, d.body) for d in md.decls]
    bodies += [(c.file, c.line, c.body) for c in md.calls]

    for file, line, body in bodies:
        for root, parts in hcl.traversals(body):
            if root == "var" and parts:
                used_vars.add(parts[0])
                if parts[0] not in declared_vars:
                    out.append(_f("TF001", f'var.{parts[0]} is not declared in this module',
                                  f"{rel}/{os.path.basename(file)}:{line}", where))
            elif root == "local" and parts:
                used_locals.add(parts[0])
                if parts[0] not in declared_locals:
                    out.append(_f("TF002", f'local.{parts[0]} is not declared in this module',
                                  f"{rel}/{os.path.basename(file)}:{line}", where))

    for d in md.by("variable"):
        loc = f"{rel}/{os.path.basename(d.file)}:{d.line}"
        if d.name not in used_vars:
            out.append(_f("TF100", f'variable "{d.name}" is declared but never referenced',
                          loc, where))
        if "description" not in hcl.top_level_attrs(d.body):
            out.append(_f("TF202", f'variable "{d.name}" has no description', loc, where))

    out.extend(
        _f("TF101", f"local.{d.name} is assigned but never referenced",
           f"{rel}/{os.path.basename(d.file)}:{d.line}", where)
        for d in md.by("local") if d.name not in used_locals)

    out.extend(
        _f("TF203", f'output "{d.name}" has no description',
           f"{rel}/{os.path.basename(d.file)}:{d.line}", where)
        for d in md.by("output") if "description" not in hcl.top_level_attrs(d.body))

    # hardcoded credentials, reusing the redaction rules
    for d in md.decls:
        if not d.raw:
            continue
        _, n = redact(d.raw)
        if n:
            out.append(_f("TF106",
                          f"{n} value(s) in {d.kind} \"{d.name}\" look like credentials; "
                          f"move them to a secret manager or a variable",
                          f"{rel}/{os.path.basename(d.file)}:{d.line}", where))

    # firewall / security rules open to the world
    for d in md.by("resource"):
        if not d.raw or not _OPEN_CIDR.search(d.raw):
            continue
        if re.search(r"firewall|security_group|security_rule|ingress|source_ranges", d.raw, re.IGNORECASE):
            out.append(_f("TF108",
                          f'{d.type}.{d.name} allows 0.0.0.0/0 - confirm this is intended',
                          f"{rel}/{os.path.basename(d.file)}:{d.line}", where))

    # ---- best practice: typing and self-documentation --------------------
    for d in md.by("variable"):
        loc = f"{rel}/{os.path.basename(d.file)}:{d.line}"
        attrs = hcl.top_level_attrs(d.body)
        if "type" not in attrs:
            out.append(_f("TF300",
                          f'variable "{d.name}" has no type, so anything can be passed to it',
                          loc, where))
        elif re.search(r"^\s*type\s*=\s*any\s*$", d.body, re.MULTILINE):
            out.append(_f("TF301", f'variable "{d.name}" is typed any', loc, where))
        if _SECRETISH.search(d.name) and "sensitive" not in attrs:
            out.append(_f("TF302",
                          f'variable "{d.name}" looks like a secret but is not marked '
                          f"sensitive, so its value can appear in plan output", loc, where))

    for d in md.by("output"):
        attrs = hcl.top_level_attrs(d.body)
        if "sensitive" in attrs:
            continue
        # An identifier *for* a secret is not the secret. Judge the value as
        # well as the name: `output "pg_conn_secret" { value = ...secret_id }`
        # exposes an id, not a credential.
        tails = [parts[-1] for _r, parts in hcl.traversals(d.body) if parts]
        if _SECRET_REFERENCE.search(d.name) or any(_SECRET_REFERENCE.search(t) for t in tails):
            continue
        if _SECRETISH.search(d.name) or _SECRETISH.search(d.body):
            out.append(_f("TF303",
                          f'output "{d.name}" exposes a secret-looking value without '
                          f"sensitive = true",
                          f"{rel}/{os.path.basename(d.file)}:{d.line}", where))

    # ---- best practice: risky lifecycle and escape hatches ----------------
    for d in md.by("resource"):
        loc = f"{rel}/{os.path.basename(d.file)}:{d.line}"
        raw = d.raw or ""
        if re.search(r"^\s*force_destroy\s*=\s*true", raw, re.MULTILINE):
            out.append(_f("TF110",
                          f"{d.type}.{d.name} sets force_destroy = true; a destroy will "
                          f"take the contents with it", loc, where))
        if re.search(r"^\s*deletion_protection\s*=\s*false", raw, re.MULTILINE):
            out.append(_f("TF111",
                          f"{d.type}.{d.name} disables deletion protection", loc, where))
        if _PUBLIC_PRINCIPAL.search(raw):
            out.append(_f("TF112",
                          f"{d.type}.{d.name} grants access to allUsers - this is public "
                          f"to the internet", loc, where))
        if _PROVISIONER.search(raw):
            out.append(_f("TF109",
                          f"{d.type}.{d.name} uses a provisioner; Terraform treats these as "
                          f"a last resort because they are not tracked in state", loc, where))
        if d.name == d.type:
            out.append(_f("TF309",
                          f'{d.type} is named "{d.name}", which repeats the type; '
                          f'"this" or a role name reads better', loc, where))

    out.extend(
        _f("TF307", f'module "{c_.name}" uses count = length(...); for_each keys by '
                    f"value, so inserting an element does not recreate the rest",
           f"{rel}/{os.path.basename(c_.file)}:{c_.line}", where)
        for c_ in md.calls if _COUNT_OVER_LIST.search(c_.body))
    out.extend(
        _f("TF307", f"{d.type}.{d.name} uses count = length(...); for_each keys by "
                    f"value, so inserting an element does not recreate the rest",
           f"{rel}/{os.path.basename(d.file)}:{d.line}", where)
        for d in md.by("resource") if _COUNT_OVER_LIST.search(d.body))

    # ---- best practice: size and shape ------------------------------------
    n_vars = len(md.by("variable"))
    if n_vars > MANY_INPUTS:
        out.append(_f("TF304",
                      f"{n_vars} input variables - consider grouping related ones into "
                      f"an object, or splitting the module", rel, where))

    for path in sorted({d.file for d in md.decls}):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                n = sum(1 for _ in fh)
        except OSError:
            continue
        if n > BIG_FILE_LINES:
            out.append(_f("TF305", f"{os.path.basename(path)} is {n} lines - consider "
                                   f"splitting it by concern",
                          f"{rel}/{os.path.basename(path)}", where))

    # ---- best practice: repeated magic literals ---------------------------
    counts: dict[str, list[int]] = {}
    for ln, val in ((x[1], x[2]) for x in md.strings):
        v = val.strip()
        if len(v) < 8 or "${" in v or v.endswith((".tf", ".sh", ".py")):
            continue
        counts.setdefault(v, []).append(ln)
    for v, lines in sorted(counts.items()):
        if len(lines) >= REPEATED_LITERAL_MIN:
            out.append(_f("TF308",
                          f'"{v}" appears {len(lines)} times; a local or variable would '
                          f"keep them in step",
                          f"{rel} (lines {', '.join(str(x) for x in lines[:6])})", where))

    # module sources
    for c in md.calls:
        loc = f"{rel}/{os.path.basename(c.file)}:{c.line}"
        if c.source.startswith(("./", "../")):
            if not c.resolved_dir:
                out.append(_f("TF005",
                              f'module "{c.name}" points at {c.source}, which was not found '
                              f"in the scanned paths", loc, where))
        elif c.source and not _PINNED_SOURCE.search(c.source):
            out.append(_f("TF105",
                          f'module "{c.name}" uses {c.source} with no version or ?ref pin',
                          loc, where))

    # Scripts named in HCL that are not on disk. Only strings that actually
    # look like a path reference count: a bucket object's `name` may end in
    # .sh and is a remote object key, not a file.
    for f_, ln, val in md.strings:
        v = val.strip()
        looks_like_path = v.startswith(("./", "../", "/")) or "${path." in v
        if (looks_like_path and v.endswith((".sh", ".bash", ".py", ".ps1"))
                and os.path.basename(v) not in known_scripts):
            out.append(_f("TF008", f"{v} is referenced but no such file was scanned",
                          f"{rel}/{os.path.basename(f_)}:{ln}", where))

    return out


def _shared_module_checks(md, rel) -> list[Finding]:
    """Rules that apply only to a module meant to be reused."""
    return [
        _f("TF113",
           f'this module declares provider "{d.name}"; a reusable module should '
           f"inherit providers from its caller instead",
           f"{rel}/{os.path.basename(d.file)}:{d.line}", rel)
        for d in md.by("provider")]


def _root_checks(md, rel) -> list[Finding]:
    """Checks that only make sense for a root module.

    These read parsed structure, never raw file text: an earlier version
    grepped the source for "required_version" and was satisfied by a comment
    saying the file had none.
    """
    out: list[Finding] = []
    if not md.has_backend:
        out.append(_f("TF102",
                      "no backend block: state would be written locally, which usually means "
                      "it is not shared or backed up", rel, rel))
    if not md.required_version:
        out.append(_f("TF104",
                      "no required_version: a different Terraform version can silently "
                      "produce a different plan", rel, rel))
    for prov, pinned in sorted(md.required_providers.items()):
        if not pinned:
            out.append(_f("TF103", f'provider "{prov}" has no version constraint', rel, rel))
    return out


# --------------------------------------------------------------------------
# graph-level checks
# --------------------------------------------------------------------------

def _graph_checks(graph: dict) -> list[Finding]:
    out: list[Finding] = []
    nodes = {n["id"]: n for n in graph["nodes"]}

    def scope_of(node: dict) -> str:
        """Readable project label, never a raw node id."""
        proj = nodes.get(node.get("project") or "", {})
        return proj.get("path") or node.get("path") or ""

    dep = [e for e in graph["edges"] if e["kind"] in ("ref", "input", "depends_on")]
    adj: dict[str, list[str]] = {}
    for e in dep:
        adj.setdefault(e["source"], []).append(e["target"])

    # cycles, via iterative DFS colouring
    colour: dict[str, int] = {}
    for start in list(adj):
        if colour.get(start):
            continue
        stack = [(start, iter(adj.get(start, [])))]
        path = [start]
        colour[start] = 1
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                colour[node] = 2
                stack.pop()
                path.pop()
                continue
            if colour.get(nxt) == 1:
                i = path.index(nxt) if nxt in path else 0
                loop = " -> ".join(p.split("|")[-1] for p in [*path[i:], nxt])
                out.append(_f("TF007", f"cycle: {loop}",
                              nodes.get(nxt, {}).get("file", nxt),
                              scope_of(nodes.get(nxt, {}))))
                colour[nxt] = 2
                continue
            if colour.get(nxt) is None:
                colour[nxt] = 1
                path.append(nxt)
                stack.append((nxt, iter(adj.get(nxt, []))))

    linked = {e["source"] for e in dep} | {e["target"] for e in dep}
    out.extend(
        _f("TF107",
           f"{n['label']} neither references anything nor is referenced; "
           f"often fine, but worth confirming it is still needed",
           n.get("file", ""), scope_of(n))
        for n in graph["nodes"] if n["kind"] == "resource" and n["id"] not in linked)

    instantiated = {e["source"] for e in graph["edges"] if e["kind"] == "instantiates"}
    for n in graph["nodes"]:
        if n["kind"] == "moduledef" and n["id"] not in instantiated:
            out.append(_f("TF200", f"{n['path']} is never used by any scanned project",
                          n["path"]))
        if n["kind"] == "script" and not any(
                e["target"] == n["id"] and e["kind"] == "runs" for e in graph["edges"]):
            out.append(_f("TF201", f"{n['path']} is not referenced from any .tf file",
                          n["path"]))
    return out


def _module_arg_checks(defs, roots, rel) -> list[Finding]:
    """Arguments passed at a call site versus what the child declares."""
    out: list[Finding] = []
    for d, md in defs.items():
        for c in md.calls:
            if not c.resolved_dir or c.resolved_dir not in defs:
                continue
            child = defs[c.resolved_dir]
            declared = {v.name: v for v in child.by("variable")}
            passed = {k for k, _ in hcl.attr_exprs(c.body)} - {
                "source", "version", "count", "for_each", "providers", "depends_on"}
            loc = f"{rel(c.file)}:{c.line}"
            for name, var in declared.items():
                if name not in passed and "default" not in hcl.top_level_attrs(var.body):
                    out.append(_f("TF003",
                                  f'module "{c.name}" does not pass required variable '
                                  f'"{name}" (declared in {rel(child.dir)} with no default)',
                                  loc, rel(d)))
            out.extend(
                _f("TF004", f'module "{c.name}" passes "{name}", which '
                            f"{rel(child.dir)} does not declare", loc, rel(d))
                for name in sorted(passed - set(declared)))
    return out


# --------------------------------------------------------------------------

def run(defs, roots, scripts, graph, rel) -> list[Finding]:
    """Run every rule. *rel* maps an absolute path to its display form."""
    known_scripts = {os.path.basename(s) for s in scripts}
    findings: list[Finding] = []

    for d, md in defs.items():
        findings += _module_checks(md, rel(d), known_scripts)
        if d in roots:
            findings += _root_checks(md, rel(d))
        else:
            findings += _shared_module_checks(md, rel(d))
        for err in md.errors:
            if "duplicate" in err:
                findings.append(_f("TF006", err.split(": ", 1)[-1], rel(d), rel(d)))

    findings += _module_arg_checks(defs, roots, rel)
    findings += _graph_checks(graph)

    order = {s: i for i, s in enumerate(SEVERITIES)}
    findings.sort(key=lambda f: (order[f.severity], f.rule, f.where, f.detail))
    return findings


def summarise(findings: list[Finding]) -> dict[str, int]:
    counts = {s: 0 for s in SEVERITIES}
    for f in findings:
        counts[f.severity] += 1
    return counts
