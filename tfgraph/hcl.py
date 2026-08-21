"""Minimal HCL2 reader: enough structure to build a dependency graph.

Deliberately not a full HCL implementation. It answers three questions:
  1. what blocks does this file declare, and on which lines
  2. what does each block's body reference (traversals like
     ``google_compute_network.this.id`` or ``module.vpc.subnet_ids``)
  3. what string literals appear, so file paths to scripts can be spotted

Stdlib only, so the scanner runs anywhere ``python3`` runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Traversal roots that are always meaningful, whatever the provider.
SCOPES = {"var", "local", "module", "data", "each", "count", "path", "self", "terraform"}

# Providers whose resource types we recognise without having seen a declaration.
PROVIDER_PREFIXES = (
    "google_", "google-beta_", "aws_", "azurerm_", "azuread_", "kubernetes_",
    "helm_", "random_", "null_", "tls_", "local_", "time_", "external_",
    "archive_", "docker_", "vault_", "datadog_", "github_", "cloudflare_",
)

_TRAVERSAL = re.compile(
    r"(?<![\w.$])"                                    # not mid-identifier
    r"([A-Za-z_][A-Za-z0-9_-]*)"                      # root
    r"((?:\.[A-Za-z_*][A-Za-z0-9_-]*|\[[^\]\[]{0,120}\])+)"  # .attr / [idx] chain
)

_BLOCK_HEADER = re.compile(
    r"(?<![\w.])([A-Za-z_][A-Za-z0-9_-]*)"            # block type
    r"((?:\s+(?:\"[^\"\n]*\"|[A-Za-z_][A-Za-z0-9_-]*))*)"  # labels
    r"\s*\{"
)

_LABEL = re.compile(r"\"([^\"\n]*)\"|([A-Za-z_][A-Za-z0-9_-]+)")

# An attribute assignment at the start of a (stripped) line.
_ATTR = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=(?!=)", re.MULTILINE)


@dataclass
class Block:
    type: str
    labels: list[str]
    line: int
    end_line: int
    body: str                       # cleaned body text, comments/strings blanked
    body_offset: int                # offset of body within the cleaned file
    children: list[Block] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.labels[0] if self.labels else ""


@dataclass
class ParsedFile:
    path: str
    blocks: list[Block]
    strings: list[tuple[int, str]]  # (line, literal value)
    errors: list[str] = field(default_factory=list)


def _blank(n: int) -> str:
    return " " * n


def scan(src: str) -> tuple[str, list[tuple[int, str]]]:
    """Blank out comments and string bodies, preserving offsets.

    Interpolation interiors (``${...}``) survive, because that is where
    references hide. Returns the cleaned text plus every string literal
    encountered, paired with its 1-based line number.
    """
    out: list[str] = []
    strings: list[tuple[int, str]] = []
    i, n, line = 0, len(src), 1

    def emit(text: str) -> None:
        out.append(text)

    while i < n:
        c = src[i]

        # -- line comments -------------------------------------------------
        if c == "#" or (c == "/" and src.startswith("//", i)):
            j = src.find("\n", i)
            j = n if j < 0 else j
            emit(_blank(j - i))
            i = j
            continue

        # -- block comments ------------------------------------------------
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            chunk = src[i:j]
            emit("".join(ch if ch == "\n" else " " for ch in chunk))
            line += chunk.count("\n")
            i = j
            continue

        # -- heredocs ------------------------------------------------------
        if src.startswith("<<", i):
            m = re.match(r"<<-?\s*([A-Za-z_][A-Za-z0-9_]*)", src[i:])
            if m:
                tag = m.group(1)
                head_len = m.end()
                emit(_blank(head_len))
                i += head_len
                nl = src.find("\n", i)
                if nl < 0:
                    emit(_blank(n - i))
                    break
                emit(_blank(nl - i) + "\n")
                i = nl + 1
                line += 1
                end = re.compile(r"^[ \t]*" + re.escape(tag) + r"[ \t]*$", re.MULTILINE)
                m2 = end.search(src, i)
                stop = m2.end() if m2 else n
                body = src[i:stop]
                emit(_keep_interpolations(body))
                line += body.count("\n")
                i = stop
                continue

        # -- quoted strings --------------------------------------------------
        if c == '"':
            j, depth, lit = i + 1, 0, []
            while j < n:
                ch = src[j]
                if ch == "\\" and depth == 0:
                    lit.append(src[j:j + 2])
                    j += 2
                    continue
                if depth == 0 and ch == '"':
                    break
                if src.startswith("${", j):
                    depth += 1
                    lit.append("${")
                    j += 2
                    continue
                if depth > 0 and ch == "}":
                    depth -= 1
                    lit.append("}")
                    j += 1
                    continue
                lit.append(ch)
                j += 1
            raw = "".join(lit)
            strings.append((line, raw))
            chunk = src[i:min(j + 1, n)]
            emit(_keep_interpolations(chunk))
            line += chunk.count("\n")
            i = min(j + 1, n)
            continue

        if c == "\n":
            line += 1
        emit(c)
        i += 1

    return "".join(out), strings


def _keep_interpolations(text: str) -> str:
    """Blank literal characters but leave ``${...}`` interiors intact."""
    res: list[str] = []
    i, n, depth = 0, len(text), 0
    while i < n:
        if text.startswith("${", i) and depth == 0:
            depth = 1
            res.append("  ")
            i += 2
            continue
        ch = text[i]
        if depth > 0:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                res.append(" ")
                i += 1
                continue
            res.append(ch)
        else:
            res.append("\n" if ch == "\n" else " ")
        i += 1
    return "".join(res)


def _match_brace(text: str, open_idx: int) -> int:
    """Index just past the ``}`` matching the ``{`` at *open_idx*."""
    depth, i, n = 0, open_idx, len(text)
    while i < n:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def _parse_blocks(clean: str, src: str, start: int, stop: int, line_of) -> list[Block]:
    blocks: list[Block] = []
    i = start
    while i < stop:
        m = _BLOCK_HEADER.search(clean, i, stop)
        if not m:
            break
        open_idx = m.end() - 1
        close = _match_brace(clean, open_idx)
        # Labels were blanked by scan(); offsets are preserved, so read them
        # back out of the original source, skipping the block-type token.
        header = src[m.start() + len(m.group(1)):m.end()]
        labels = [a or b for a, b in _LABEL.findall(header)]
        body_start, body_end = open_idx + 1, max(open_idx + 1, close - 1)
        blk = Block(
            type=m.group(1),
            labels=labels,
            line=line_of(m.start()),
            end_line=line_of(max(open_idx, close - 1)),
            body=clean[body_start:body_end],
            body_offset=body_start,
        )
        blk.children = _parse_blocks(clean, src, body_start, body_end, line_of)
        blocks.append(blk)
        i = close
    return blocks


def parse(path: str, src: str) -> ParsedFile:
    clean, strings = scan(src)
    starts = [0]
    for idx, ch in enumerate(clean):
        if ch == "\n":
            starts.append(idx + 1)

    def line_of(off: int) -> int:
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= off:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    errors = []
    if clean.count("{") != clean.count("}"):
        errors.append("unbalanced braces; block extraction may be incomplete")
    blocks = _parse_blocks(clean, src, 0, len(clean), line_of)
    return ParsedFile(path, blocks, strings, errors)


def traversals(text: str, known_types: set[str] | None = None) -> list[tuple[str, list[str]]]:
    """Extract ``(root, parts)`` reference chains from an expression region."""
    known_types = known_types or set()
    found: list[tuple[str, list[str]]] = []
    for m in _TRAVERSAL.finditer(text):
        root = m.group(1)
        if (root not in SCOPES and root not in known_types
                and not root.startswith(PROVIDER_PREFIXES)):
            continue
        parts = [p for p in re.findall(r"\.([A-Za-z_*][A-Za-z0-9_-]*)", m.group(2))]
        if parts:
            found.append((root, parts))
    return found


def attributes(body: str) -> list[str]:
    """Names of attributes assigned directly in this body."""
    return _ATTR.findall(body)


def attr_exprs(body: str) -> list[tuple[str, str]]:
    """``name = expression`` pairs from a block body.

    An expression runs to the end of its line, or further while brackets stay
    open, so multi-line lists, maps and function calls survive intact.
    """
    out: list[tuple[str, str]] = []
    lines = body.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=(?!=)(.*)$", lines[i])
        if not m:
            i += 1
            continue
        name, rest = m.group(1), m.group(2)
        depth = rest.count("(") - rest.count(")") + rest.count("[") - rest.count("]") \
            + rest.count("{") - rest.count("}")
        parts = [rest]
        j = i + 1
        while depth > 0 and j < len(lines):
            ln = lines[j]
            depth += ln.count("(") - ln.count(")") + ln.count("[") - ln.count("]") \
                + ln.count("{") - ln.count("}")
            parts.append(ln)
            j += 1
        out.append((name, "\n".join(parts)))
        i = j if j > i else i + 1
    return out


def top_level_attrs(body: str) -> set[str]:
    """Attribute names assigned at brace depth 0 of *body*.

    ``attributes()`` also reports attributes of nested blocks, which is wrong
    when asking "does this variable declare a default?" - a nested block could
    supply the name instead.
    """
    names: set[str] = set()
    depth = 0
    for m in re.finditer(r"[{}]|(?<![\w.\-])([A-Za-z_][A-Za-z0-9_-]*)\s*=(?!=)", body):
        tok = m.group(0)
        if tok == "{":
            depth += 1
        elif tok == "}":
            depth -= 1
        elif depth == 0:
            names.add(m.group(1))
    return names
