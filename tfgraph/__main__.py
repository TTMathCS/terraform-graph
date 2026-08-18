"""Command line entry point:  python3 -m tfgraph scan <dir> [-o out.html]"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

from .render import render
from .scan import build, discover


def _cmd_scan(args: argparse.Namespace) -> int:
    root = os.path.normpath(args.path)
    if not os.path.isdir(root):
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 2

    graph = build(root)
    projects = [n for n in graph["nodes"] if n["kind"] == "project"]
    if not projects:
        print(f"error: found no Terraform root modules under {root}\n"
              f"       a root module is a directory with a backend or provider block "
              f"that no other module imports", file=sys.stderr)
        return 1

    out = args.output or "tfgraph.html"
    if out.endswith(".json"):
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(graph, fh, indent=2)
    else:
        title = args.title or os.path.basename(os.path.abspath(root))
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(render(graph, title))
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(graph, fh, indent=2)

    kinds = Counter(n["kind"] for n in graph["nodes"])
    edges = Counter(e["kind"] for e in graph["edges"])
    print(f"scanned {root}")
    print(f"  projects        {kinds['project']}")
    print(f"  shared modules  {kinds['moduledef']}")
    print(f"  module calls    {kinds['module']}")
    print(f"  resources       {kinds['resource']}")
    print(f"  data sources    {kinds['data']}")
    print(f"  scripts         {kinds['script']}")
    print(f"  dependencies    {edges['ref'] + edges['input'] + edges['depends_on']}")
    if edges.get("remote_state"):
        print(f"  cross-project   {edges['remote_state']}  (terraform_remote_state)")
    if graph["diagnostics"]:
        print(f"  diagnostics     {len(graph['diagnostics'])} (shown in the report)")
    print(f"wrote {out}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    root = os.path.normpath(args.path)
    defs, roots, scripts = discover(root)
    shared = [d for d in defs if d not in roots]
    print(f"{len(roots)} root project(s):")
    for r in roots:
        md = defs[r]
        be = md.backend.get("type") if md.backend else None
        print(f"  {os.path.relpath(r, root):40s} "
              f"{len(md.by('resource')):3d} res  {len(md.calls):2d} module calls"
              f"{'  backend=' + be if be else ''}")
    print(f"\n{len(shared)} shared module(s):")
    for s in sorted(shared):
        md = defs[s]
        print(f"  {os.path.relpath(s, root):40s} "
              f"{len(md.by('resource')):3d} res  {len(md.by('variable')):2d} in  "
              f"{len(md.by('output')):2d} out  {len(md.calls):2d} submodule calls")
    print(f"\n{len(scripts)} script(s):")
    for s in scripts:
        print(f"  {os.path.relpath(s, root)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="tfgraph",
        description="Scan a tree of Terraform projects and render an interactive, "
                    "drill-down dependency graph. Reads .tf files directly: no "
                    "terraform init, no providers, no cloud credentials.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="build the graph and write HTML (or JSON)")
    s.add_argument("path", nargs="?", default=".", help="directory to scan (default: .)")
    s.add_argument("-o", "--output", help="output file; .html or .json (default: tfgraph.html)")
    s.add_argument("--json", help="also write the graph IR to this path")
    s.add_argument("--title", help="title shown in the report")
    s.set_defaults(fn=_cmd_scan)

    l = sub.add_parser("list", help="print the discovered inventory and exit")
    l.add_argument("path", nargs="?", default=".", help="directory to scan (default: .)")
    l.set_defaults(fn=_cmd_list)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
