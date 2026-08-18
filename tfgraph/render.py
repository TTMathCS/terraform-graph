"""Emit a single self-contained HTML file.

The UI lives in ``template.html`` next to this module — a real HTML file, so
editors highlight and lint it — and this module does nothing but inline the
graph JSON into it.

The result has no CDN links, no build step and no external assets, so it works
offline, from a ``file://`` URL, and behind a strict CSP.
"""

from __future__ import annotations

import json
import os

TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template.html")


def load_template() -> str:
    with open(TEMPLATE_PATH, "r", encoding="utf-8") as fh:
        return fh.read()


def render(graph: dict, title: str = "tfgraph") -> str:
    payload = json.dumps(graph, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")  # keep the JSON out of the HTML parser's way
    return load_template().replace("__DATA__", payload).replace("__TITLE__", title)
