"""Strip credentials out of HCL snippets before they are embedded in a report.

The report inlines real Terraform source, and Terraform files routinely carry
hardcoded passwords, tokens and connection strings. A report is meant to be
shared - committed, mailed, published to Pages - so redaction is on by default
and has to be switched off deliberately.

Two independent rules, because either alone misses real cases:

* **by attribute name** - ``password``, ``secret``, ``token`` and friends have
  their value replaced whatever it looks like.
* **by value shape** - AWS keys, GitHub and Slack tokens, JWTs, PEM bodies and
  ``scheme://user:pass@host`` credentials are replaced wherever they appear,
  including under an innocent-looking attribute name.

This reduces exposure; it is not a guarantee. A value with no telltale name and
no recognisable shape - an unlabelled base64 blob, say - can still get through,
which is why the report says how many redactions were made rather than claiming
the output is clean.
"""

from __future__ import annotations

import re

PLACEHOLDER = '"<redacted by tfgraph>"'

# Attribute names whose value is replaced regardless of what it looks like.
_SECRET_KEY = re.compile(
    r"""^(\s*)(
        [A-Za-z0-9_-]*(
            password | passwd | secret | token | api[_-]?key | apikey |
            private[_-]?key | credential | client[_-]?secret | access[_-]?key |
            secret[_-]?key | auth | passphrase | signing[_-]?key | shared[_-]?key |
            connection[_-]?string | conn[_-]?str | sas[_-]?token | pre[_-]?shared
        )[A-Za-z0-9_-]*
    )(\s*=\s*)(".*?"|'.*?')\s*$""",
    re.IGNORECASE | re.VERBOSE,
)

# Attribute names that merely *reference* a secret rather than containing one.
# Redacting these would hide useful wiring and reveal nothing.
_SAFE_KEY = re.compile(
    r"^\s*[A-Za-z0-9_-]*("
    r"secret_id|secret_name|key_name|key_ring|key_vault_id|kms_key_id|"
    r"key_algorithm|token_url|auth_url|secret_arn|secret_version|"
    r"password_policy|auth_type|token_type|credential_source"
    r")[A-Za-z0-9_-]*\s*=",
    re.IGNORECASE,
)

# Value shapes that are credentials wherever they turn up.
_SECRET_VALUE: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"\b(AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{12,}\b"), "<redacted:aws-key>", "A"),
    (re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "<redacted:github-token>", "gh"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "<redacted:github-token>", "github_pat_"),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"), "<redacted:slack-token>", "xox"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "<redacted:google-api-key>", "AIza"),
    (re.compile(r"\bey[A-Za-z0-9_-]{8,}\.ey[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "<redacted:jwt>", "ey"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "<redacted:api-key>", "sk-"),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}\b"), "<redacted:gitlab-token>", "glpat-"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b"), "<redacted:npm-token>", "npm_"),
    # scheme://user:password@host - keep the shape, drop the credentials.
    # Every quantifier is bounded: an unbounded prefix before "://" is retried
    # at each position, which is quadratic on a long line and hangs the scan.
    (re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]{0,20}://)[^\s:/@\"']{1,128}:[^\s:/@\"']{1,128}@"),
     r"\1<redacted:credentials>@", "://"),
]

# A single line longer than this is data, not configuration a human wrote.
# Value-shape scanning is skipped for it; name-based redaction still applies.
MAX_SCAN_LINE = 20_000

# PEM blocks, however they are embedded.
_PEM = re.compile(
    r"(-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----)(.*?)(-----END [A-Z0-9 ]*PRIVATE KEY-----)",
    re.DOTALL,
)


def redact(text: str) -> tuple[str, int]:
    """Return ``(redacted_text, number_of_redactions)``."""
    if not text:
        return text, 0
    count = 0

    def pem_sub(m: re.Match) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}\n<redacted by tfgraph>\n{m.group(3)}"

    text = _PEM.sub(pem_sub, text)

    out_lines = []
    for line in text.splitlines():
        if not _SAFE_KEY.match(line):
            m = _SECRET_KEY.match(line)
            if m:
                count += 1
                out_lines.append(f"{m.group(1)}{m.group(2)}{m.group(4)}{PLACEHOLDER}")
                continue
        scanned = line
        if len(scanned) <= MAX_SCAN_LINE:
            for rx, repl, guard in _SECRET_VALUE:
                if guard and guard not in scanned:
                    continue          # cheap substring test before the regex
                scanned, n = rx.subn(repl, scanned)
                count += n
        out_lines.append(scanned)

    return "\n".join(out_lines), count
