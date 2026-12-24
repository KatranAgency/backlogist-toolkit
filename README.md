English | [Russian](README.ru.md)

# backlogist-toolkit

A set of small quality checks for text and web projects: stdlib-only Python scripts that find garbled encodings, dead links, broken HTML and stale documentation, and a git pre-commit hook that blocks a commit when a blocking check fails.

There is nothing to install. Copy `quality-kit/` into your project and run the scripts.

## Gates

Eleven checks can fail. Each has a violating example in `examples/` and a test in `tests/`.

| Gate | What it catches | Threshold | Mode |
|---|---|---|---|
| `build-lint/mojibake` | Garbled text from a wrong code page, including double-encoded Cyrillic, in html, js, css, md, yaml | >= 1 | fail |
| `build-lint/html_refs` | Local `src` and `href` in .html files that point to a missing file | >= 1 | fail |
| `build-lint/encoding` | Byte order mark, invalid UTF-8, or CRLF and LF mixed in one file | >= 1 | fail |
| `build-lint/tag_mismatch` | Unclosed or surplus HTML tags (script, style, svg and comments are ignored) | >= 1 | fail |
| `build-lint/hardcoded` | `localhost`, `127.0.0.1`, `0.0.0.0` and quoted `api_key`, `secret`, `password`, `token` values of 8 or more characters in html, js, css; files with simulator, mock, test, spec or fixture in the name are skipped | >= 1 | fail |
| `build-lint/duplicate_ids` | The same `id="..."` used twice in one .html file | >= 1 | fail |
| `doc-health/registry_sync` | .md and .yaml files missing from the document registry, and registry rows without a file | >= 1 | fail |
| `doc-health/links` | Broken relative links in .md files (external links, anchors and mailto are skipped) | >= 1 | fail |
| `doc-health/headers` | Missing header fields (Purpose, Audience, Status, Created, Updated, Related) in the first 15 lines of a .md file | >= 1 | fail |
| `doc-health/mojibake` | Garbled text in .md files, the seven single-symbol patterns only | >= 1 | fail |
| `doc-obligations` | A module with no document (fail); code newer than its document (warn) | >= 1 | fail, warn |

`fail` means the script exits with code 1. For `doc-obligations`, `warn` also gives exit code 1; the two differ in the status printed per module.

Six more checks only report and never change an exit code: `build-lint/console`, `build-lint/todos`, `build-lint/file_size` (files over 700 lines), `doc-health/language`, `doc-health/status_report` and `doc-health/stale`. They have no example.

## Run

Python 3.10 or newer, no third-party packages.

```
python3 quality-kit/build-lint.py --project .
python3 quality-kit/doc-health.py --project .
python3 quality-kit/quality-gate.py --project .
```

`quality-gate.py` runs all three checkers and prints only what failed. Exit codes: 0 all passed, 2 findings, 3 a check did not run. Installation of the pre-commit hook and the documentation scaffold is described in [quality-kit/DEPLOY.md](quality-kit/DEPLOY.md).

## Example

Every violating file in `examples/` carries an extra `.example` suffix, so that the checkers of a repository holding this kit do not flag it. Copy one without the suffix and run its gate:

```
mkdir try
cp examples/build-lint-duplicate_ids/bad/page.html.example try/page.html
python3 -I quality-kit/build-lint.py --check duplicate_ids --json --project try
```

Output, exit code 1:

```json
{
  "checks": [
    {
      "check": "duplicate_ids",
      "issues": [
        {
          "file": "page.html",
          "duplicates": [
            {
              "id": "main",
              "lines": [
                5,
                6
              ]
            }
          ]
        }
      ],
      "files_with_issues": 1,
      "total_dupes": 1,
      "ok": false
    }
  ]
}
```

The command for each of the eleven gates is listed in [examples/README.md](examples/README.md). The same files are exercised by `tests/test_gates.py` (`python3 -m pytest tests/`, needs pytest).

## Tools

`tools/build-client-page.py` builds one HTML page, with a table of contents, from a folder of markdown files. It is stdlib-only and runs from an empty directory: `python3 tools/build-client-page.py --help`.

## License

MIT, see [LICENSE](LICENSE). Copyright 2026 Katran Agency.

## Contact

Issues are disabled. Contact: https://backlogist.com
