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
RULES: dict[str, tuple[str, str]] = {
    "TF001": ("error", "reference to an undeclared variable"),
    "TF002": ("error", "reference to an undeclared local"),
    "TF003": ("error", "required module argument not passed"),
    "TF004": ("error", "unknown argument passed to module"),
    "TF005": ("error", "local module source does not exist"),
    "TF006": ("error", "duplicate resource or data address"),
    "TF007": ("error", "dependency cycle"),
    "TF008": ("error", "referenced script file is missing"),
    "TF100": ("warning", "declared variable is never used"),
    "TF101": ("warning", "declared local is never used"),
    "TF102": ("warning", "no backend configured - state is local"),
    "TF103": ("warning", "provider version is not constrained"),
    "TF104": ("warning", "no required_version for Terraform itself"),
    "TF105": ("warning", "remote module source is not pinned"),
    "TF106": ("warning", "possible hardcoded credential"),
    "TF107": ("info", "resource has no dependencies in either direction"),
    "TF108": ("warning", "rule open to the whole internet"),
    "TF200": ("info", "shared module is never instantiated"),
    "TF201": ("info", "script is never referenced from Terraform"),
    "TF202": ("info", "input variable has no description"),
    "TF203": ("info", "output has no description"),
}


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    detail: str
    where: str                      # file:line, or a logical location
    scope: str = ""                 # project / module the finding sits in
    tags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _f(rule: str, detail: str, where: str, scope: str = "") -> Finding:
    sev, title = RULES[rule]
    return Finding(rule=rule, severity=sev, title=title, detail=detail,
                   where=where, scope=scope)


# --------------------------------------------------------------------------
# per-directory checks: things decidable from one module's own source
# --------------------------------------------------------------------------

_OPEN_CIDR = re.compile(r'"(?:0\.0\.0\.0/0|::/0)"')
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
