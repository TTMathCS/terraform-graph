# Security

## Reporting a vulnerability

Open a [security advisory](https://github.com/TTMathCS/terraform-graph/security/advisories/new),
or a normal issue if the problem is not exploitable. Please do not post working
exploit input in a public issue.

## Threat model

tfgraph reads Terraform source and writes an HTML file. It never runs
`terraform`, never contacts a provider, never reads cloud credentials, and has
no network code and no dependencies outside the standard library. The inputs it
trusts least are the `.tf` files themselves, and it treats them as hostile text
rather than as code:

| Concern | How it is handled |
| --- | --- |
| **Credentials in the report** | Source snippets are redacted before they are interned, so the JSON IR is as safe as the HTML. Rules match both attribute *names* (`password`, `token`, `private_key`, …) and value *shapes* (cloud keys, JWTs, PEM bodies, `scheme://user:pass@host`). See the Security section of the README. |
| **HTML/script injection** | The report builds every dynamic node with `createElement`/`textContent`. There is no `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `new Function` anywhere in the template, and a test asserts that. Embedded JSON has `</` escaped so a crafted resource name cannot close the `<script>` block. |
| **Catastrophic backtracking** | Every regex over untrusted text uses bounded quantifiers behind a cheap literal pre-guard, and lines beyond `MAX_SCAN_LINE` are skipped. A 500 KB single line is a test case. |
| **Resource exhaustion** | Files over `MAX_FILE_BYTES` (8 MB) are skipped with a diagnostic; module recursion stops at `MAX_MODULE_DEPTH` (12); snippets are capped at `MAX_SNIPPET_LINES`. |
| **Path traversal** | A module `source` is resolved only by *membership*: the candidate path must already be a directory the walk discovered under your scan roots. `source = "../../../../etc"` therefore becomes an unresolved node, never a read. Script references work the same way. |
| **Symlinks** | `os.walk` runs with `followlinks=False`, so a directory symlink is never descended into. A symlinked `.tf` *file* inside a scanned directory is still read, like any other file there — the size cap applies, and its content is redacted like any other source. |

### What it does not protect against

Redaction reduces exposure; it does not guarantee it. A credential that looks
like ordinary prose, under an attribute name nobody would call secret, will
survive. **Review a report before publishing it anywhere public**, and prefer
`--no-redact` only for reports that stay on your own machine.

## Synthetic credentials in this repository

`examples/messy-estate/` and the redaction tests in `tests/test_scan.py`
contain credential-shaped strings on purpose — a redactor cannot be tested
against anything else. They are invented literals and authenticate nothing.
`.gitleaks.toml` allowlists exactly those, narrowly, so a real leak would still
be reported.
