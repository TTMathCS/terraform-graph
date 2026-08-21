"""Command line entry point:  python3 -m tfgraph scan <dir> [-o out.html]"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
import webbrowser
from collections import Counter

from . import __version__
from .checks import CATEGORIES, RULES, SEVERITIES
from .render import render
from .scan import build, discover


def _disp(p: str, paths: list[str]) -> str:
    """Readable form of *p*, matching how the report labels the same node:
    bare when one path was scanned, repository-prefixed when several were."""
    p = os.path.abspath(p)
    multi = len(paths) > 1
    best = None
    for raw_base in paths:
        base = os.path.abspath(raw_base)
        if p == base or p.startswith(base + os.sep):
            rel = os.path.relpath(p, base)
            cand = (os.path.basename(base) if rel == "."
                    else os.path.join(os.path.basename(base), rel) if multi
                    else rel)
            if best is None or len(cand) < len(best):
                best = cand
    return (best or p).replace(os.sep, "/")


COMMANDS = ("run", "scan", "check", "list")


def _check_paths(paths: list[str]) -> list[str] | None:
    bad = [p for p in paths if not os.path.isdir(p)]
    if bad:
        for p in bad:
            print(f"error: {p} is not a directory", file=sys.stderr)
            # A bare word that is not a path is usually a mistyped command,
            # since the subcommand is optional and everything else is a path.
            if os.sep not in p and not p.startswith("."):
                near = difflib.get_close_matches(p, COMMANDS, n=1, cutoff=0.6)
                if near:
                    print(f"       did you mean `tfgraph {near[0]}`?", file=sys.stderr)
        return None
    return [os.path.normpath(p) for p in paths]


def _print_findings(findings: list, severity: str, limit: int | None = None) -> None:
    floor = SEVERITIES.index(severity)
    shown = [f for f in findings if SEVERITIES.index(f["severity"]) <= floor]
    order = {s: i for i, s in enumerate(SEVERITIES)}
    shown.sort(key=lambda f: (f["scope"], order[f["severity"]], f["rule"], f["where"]))
    if limit is not None and len(shown) > limit:
        shown, clipped = shown[:limit], len(shown) - limit
    else:
        clipped = 0
    scope = object()
    for f in shown:
        if f["scope"] != scope:
            scope = f["scope"]
            print(f"\n  {scope or '(estate)'}")
        print(f"    {_SEV_ICON[f['severity']]} {f['rule']}  [{f['category']}]  {f['detail']}")
        print(f"            {f['where']}")
    if clipped:
        print(f"\n  ... {clipped} more, see `tfgraph check`")


def _cmd_run(args: argparse.Namespace) -> int:
    """The no-subcommand default: scan, check and write the report in one go."""
    roots = _check_paths(args.paths)
    if roots is None:
        return 2

    graph = build(roots, args.exclude, redact_secrets=not args.no_redact)
    projects = [n for n in graph["nodes"] if n["kind"] == "project"]
    if not projects:
        print(f"error: found no Terraform root modules under {', '.join(roots)}\n"
              f"       a root module is a directory with a backend or provider block "
              f"that no other module imports", file=sys.stderr)
        return 1

    kinds = Counter(n["kind"] for n in graph["nodes"])
    edges = Counter(e["kind"] for e in graph["edges"])
    print("scanned " + (roots[0] if len(roots) == 1 else f"{len(roots)} paths"))
    if len(roots) > 1:
        for r in roots:
            print(f"    {r}")
    print(f"  {kinds['project']} projects, {kinds['resource']} resources, "
          f"{kinds['moduledef']} shared modules, {kinds['module']} module calls, "
          f"{kinds['script']} scripts, "
          f"{edges['ref'] + edges['input'] + edges['depends_on']} dependencies")
    if edges.get("remote_state"):
        print(f"  {edges['remote_state']} cross-project links")
    if graph.get("redactions"):
        print(f"  {graph['redactions']} suspected secret(s) redacted from the report")

    findings = graph.get("findings") or []
    counts = {sev: sum(1 for f in findings if f["severity"] == sev) for sev in SEVERITIES}
    if findings:
        print("\nproblems: " + ", ".join(f"{counts[s]} {s}" for s in SEVERITIES if counts[s]))
        _print_findings(findings, args.severity, limit=args.max_problems)
        hidden = sum(counts[s] for s in SEVERITIES
                     if SEVERITIES.index(s) > SEVERITIES.index(args.severity))
        if hidden:
            print(f"\n  {hidden} more below --severity {args.severity}")
    else:
        print("\nproblems: none")

    out = args.output or "tfgraph.html"
    title = args.title or (os.path.basename(os.path.abspath(roots[0]))
                           if len(roots) == 1 else f"{len(roots)} repositories")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(render(graph, title))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(graph, fh, indent=2)
        print(f"\nwrote {out} and {args.json}")
    else:
        print(f"\nwrote {out}")

    if args.open:
        webbrowser.open("file://" + os.path.abspath(out))
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    roots = _check_paths(args.paths)
    if roots is None:
        return 2
    root = roots[0]

    graph = build(roots, args.exclude, redact_secrets=not args.no_redact)
    projects = [n for n in graph["nodes"] if n["kind"] == "project"]
    if not projects:
        print(f"error: found no Terraform root modules under {', '.join(roots)}\n"
              f"       a root module is a directory with a backend or provider block "
              f"that no other module imports", file=sys.stderr)
        return 1

    out = args.output or "tfgraph.html"
    if out.endswith(".json"):
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(graph, fh, indent=2)
    else:
        title = args.title or (os.path.basename(os.path.abspath(root))
                               if len(roots) == 1 else f"{len(roots)} repositories")
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(render(graph, title))
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(graph, fh, indent=2)

    kinds = Counter(n["kind"] for n in graph["nodes"])
    edges = Counter(e["kind"] for e in graph["edges"])
    print("scanned " + (root if len(roots) == 1 else f"{len(roots)} paths"))
    if len(roots) > 1:
        for r in roots:
            print(f"    {r}")
    print(f"  projects        {kinds['project']}")
    print(f"  shared modules  {kinds['moduledef']}")
    print(f"  module calls    {kinds['module']}")
    print(f"  resources       {kinds['resource']}")
    print(f"  data sources    {kinds['data']}")
    print(f"  scripts         {kinds['script']}")
    print(f"  dependencies    {edges['ref'] + edges['input'] + edges['depends_on']}")
    if edges.get("remote_state"):
        print(f"  cross-project   {edges['remote_state']}  (terraform_remote_state)")
    fnd = graph.get("findings") or []
    if fnd:
        counts = {sev: sum(1 for f in fnd if f["severity"] == sev) for sev in SEVERITIES}
        parts = [f"{counts[s]} {s}" for s in SEVERITIES if counts[s]]
        print(f"  issues          {', '.join(parts)}  (run `tfgraph check` for detail)")
    if not graph.get("redacted"):
        print("  WARNING: --no-redact was used, so any passwords, tokens or keys "
              "written literally in your .tf files are embedded in this report. "
              "Do not publish it.")
    elif graph.get("redactions"):
        print(f"  redacted        {graph['redactions']} suspected secret(s) "
              f"from the embedded source")
    if graph.get("unresolved_modules"):
        print(f"  NOTE: {len(graph['unresolved_modules'])} module call(s) point at "
              f"directories outside the scanned paths, so their contents are not "
              f"expanded. Add the directory to the scan to include them:")
        for u in graph["unresolved_modules"][:5]:
            print(f"    {u}")
    if graph["diagnostics"]:
        print(f"  diagnostics     {len(graph['diagnostics'])} (shown in the report)")
    print(f"wrote {out}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    paths = _check_paths(args.paths)
    if paths is None:
        return 2
    defs, roots, scripts = discover(paths, args.exclude)
    shared = [d for d in defs if d not in roots]
    print(f"{len(roots)} root project(s):")
    for r in roots:
        md = defs[r]
        be = md.backend.get("type") if md.backend else None
        print(f"  {_disp(r, paths):44s} "
              f"{len(md.by('resource')):3d} res  {len(md.calls):2d} module calls"
              f"{'  backend=' + be if be else ''}")
    print(f"\n{len(shared)} shared module(s):")
    for s in sorted(shared):
        md = defs[s]
        print(f"  {_disp(s, paths):44s} "
              f"{len(md.by('resource')):3d} res  {len(md.by('variable')):2d} in  "
              f"{len(md.by('output')):2d} out  {len(md.calls):2d} submodule calls")
    print(f"\n{len(scripts)} script(s):")
    for s in scripts:
        print(f"  {_disp(s, paths)}")
    return 0


_SEV_ICON = {"error": "E", "warning": "W", "info": "i"}


def _cmd_check(args: argparse.Namespace) -> int:
    if args.list_rules:
        for rule, (sev, cat, title) in sorted(RULES.items(),
                                              key=lambda kv: (kv[1][1], kv[1][0], kv[0])):
            print(f"  {rule}  {sev:<8} {cat:<16} {title}")
        return 0

    paths = _check_paths(args.paths)
    if paths is None:
        return 2

    graph = build(paths, args.exclude, redact_secrets=True)
    findings = graph.get("findings") or []

    floor = SEVERITIES.index(args.severity)
    shown = [f for f in findings if SEVERITIES.index(f["severity"]) <= floor]
    if args.rule:
        wanted = {r.upper() for r in args.rule}
        shown = [f for f in shown if f["rule"] in wanted]
    if args.category:
        cats = set(args.category)
        shown = [f for f in shown if f["category"] in cats]

    if args.format == "json":
        json.dump(shown, sys.stdout, indent=2)
        print()
    else:
        order = {s: i for i, s in enumerate(SEVERITIES)}
        shown = sorted(shown, key=lambda f: (f["scope"], order[f["severity"]],
                                             f["rule"], f["where"]))
        scope = object()
        for f in shown:
            if f["scope"] != scope:
                scope = f["scope"]
                print(f"\n{scope or '(estate)'}")
            print(f"  {_SEV_ICON[f['severity']]} {f['rule']}  [{f['category']}]  {f['detail']}")
            print(f"          {f['where']}")
        counts = {sev: sum(1 for f in findings if f["severity"] == sev) for sev in SEVERITIES}
        print("\n" + ", ".join(f"{counts[s]} {s}" for s in SEVERITIES))
        by_cat = {c: sum(1 for f in findings if f["category"] == c) for c in CATEGORIES}
        print("  " + " | ".join(f"{c} {by_cat[c]}" for c in CATEGORIES if by_cat[c]))
        hidden = len(findings) - len(shown)
        if hidden and not args.rule:
            print(f"{hidden} more below --severity {args.severity}")

    if args.exit_zero:
        return 0
    fail_at = 1 if args.strict else 0        # warning vs error
    return 1 if any(SEVERITIES.index(f["severity"]) <= fail_at for f in findings) else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="tfgraph",
        fromfile_prefix_chars="@",
        epilog="Scan several repositories at once:\n"
               "  tfgraph scan ~/src/net ~/src/data ~/src/app -o estate.html\n"
               "or keep the list in a file, one path per line:\n"
               "  tfgraph scan @repos.txt -o estate.html",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Scan a tree of Terraform projects and render an interactive, "
                    "drill-down dependency graph. Reads .tf files directly: no "
                    "terraform init, no providers, no cloud credentials.")
    ap.add_argument("--version", action="version", version=f"tfgraph {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=False, metavar="COMMAND")

    run = sub.add_parser(
        "run", help="scan, check and write the report (this is the default)")
    for pr in (run,):
        pr.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                        help="one or more directories to scan (default: .)")
        pr.add_argument("-o", "--output", help="report path (default: tfgraph.html)")
        pr.add_argument("--json", help="also write the graph IR here")
        pr.add_argument("--title", help="title shown in the report")
        pr.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                        help="skip directories matching this glob (repeatable)")
        pr.add_argument("--severity", choices=SEVERITIES, default="warning",
                        help="lowest severity to print (default: warning)")
        pr.add_argument("--max-problems", type=int, default=25, metavar="N",
                        help="stop printing after N problems (default: 25)")
        pr.add_argument("--no-redact", action="store_true",
                        help="embed Terraform source verbatim; do not publish the result")
        pr.add_argument("--open", action="store_true", help="open the report when done")
    run.set_defaults(fn=_cmd_run)

    s = sub.add_parser("scan", help="build the graph and write HTML (or JSON)")
    s.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                   help="one or more directories to scan (default: .). Give each "
                        "repository separately to keep unrelated sibling folders out.")
    s.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip directories matching this glob (repeatable), "
                        "e.g. --exclude '*/examples' --exclude vendor")
    s.add_argument("-o", "--output", help="output file; .html or .json (default: tfgraph.html)")
    s.add_argument("--json", help="also write the graph IR to this path")
    s.add_argument("--title", help="title shown in the report")
    s.add_argument("--no-redact", action="store_true",
                   help="embed Terraform source verbatim. Off by default: reports "
                        "inline real HCL, which often contains passwords and tokens, "
                        "and reports get shared. Only use for a local, private report.")
    s.set_defaults(fn=_cmd_scan)

    chk = sub.add_parser("check", help="report potential problems in the Terraform code")
    chk.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                     help="one or more directories to scan (default: .)")
    chk.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                     help="skip directories matching this glob (repeatable)")
    chk.add_argument("--severity", choices=SEVERITIES, default="warning",
                     help="lowest severity to display (default: warning)")
    chk.add_argument("--rule", action="append", metavar="ID",
                     help="only this rule, e.g. --rule TF003 (repeatable)")
    chk.add_argument("--category", action="append", choices=CATEGORIES, metavar="NAME",
                     help="only this category: " + ", ".join(CATEGORIES) + " (repeatable)")
    chk.add_argument("--format", choices=["text", "json"], default="text")
    chk.add_argument("--strict", action="store_true",
                     help="exit non-zero on warnings too, not just errors")
    chk.add_argument("--exit-zero", action="store_true",
                     help="always exit 0, for advisory use in CI")
    chk.add_argument("--list-rules", action="store_true",
                     help="print every rule and its severity, then exit")
    chk.set_defaults(fn=_cmd_check)

    lst = sub.add_parser("list", help="print the discovered inventory and exit")
    lst.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                   help="one or more directories to scan (default: .)")
    lst.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip directories matching this glob (repeatable)")
    lst.set_defaults(fn=_cmd_list)

    # `tfgraph ~/infra` should just work, so a leading argument that is not a
    # known subcommand is treated as a path and the default command is
    # inserted. A mistyped subcommand therefore surfaces as "not a directory",
    # which _check_paths turns into a "did you mean" hint.
    argv = list(sys.argv[1:] if argv is None else argv)
    known = set(sub.choices)
    global_flags = ("-h", "--help", "--version")
    if (not argv
            or (argv[0] not in known and not argv[0].startswith("-"))
            or (argv[0].startswith("-") and argv[0] not in global_flags)):
        argv = ["run", *argv]

    args = ap.parse_args(argv)
    if args.cmd is None:
        ap.print_help()
        return 2
    try:
        return args.fn(args)
    except BrokenPipeError:
        # `tfgraph list ... | head` closes the pipe early. Point stdout at
        # devnull so the interpreter's shutdown flush cannot re-raise, then
        # exit the way a well-behaved unix tool does.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        return 141
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
