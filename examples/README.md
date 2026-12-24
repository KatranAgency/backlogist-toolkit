# Examples

One directory per gate that can fail. Each holds two small projects:

- `bad/` breaks exactly that gate and prints its check id.
- `clean/` passes it.

The three informational checks of build-lint (`console`, `todos`, `file_size`) and the two of doc-health (`language`, `status_report`) only report and never change the exit code, so they have no example.

## Why every file ends in `.example`

The violating files are real violations: a byte order mark, a broken code page, a dead link, an unclosed tag. If they were stored under their real names, the checkers of any repository that contains this kit would flag them on every commit. So each file carries an extra `.example` suffix (`page.html.example`), which no checker scans. The tests strip the suffix while copying a project into a temporary directory, then run the gate there.

To try one by hand:

```
mkdir -p /tmp/try && cd examples/build-lint-html_refs/bad
for f in $(find . -type f); do mkdir -p "/tmp/try/$(dirname "$f")"; cp "$f" "/tmp/try/${f%.example}"; done
python3 -I ../../../quality-kit/build-lint.py --check html_refs --json --project /tmp/try
```

`doc-obligations` compares modification times, so after copying make the code older than its document (`touch -d '1 hour ago' src/app.py`) before running it on `clean/`.

## Gates

| Directory | Command (run on the copied project) | Check id in output |
|---|---|---|
| `build-lint-mojibake` | `build-lint.py --check mojibake --json --project DIR` | `mojibake` |
| `build-lint-html_refs` | `build-lint.py --check html_refs --json --project DIR` | `html_refs` |
| `build-lint-encoding` | `build-lint.py --check encoding --json --project DIR` | `encoding` |
| `build-lint-tag_mismatch` | `build-lint.py --check tag_mismatch --json --project DIR` | `tag_mismatch` |
| `build-lint-hardcoded` | `build-lint.py --check hardcoded --json --project DIR` | `hardcoded` |
| `build-lint-duplicate_ids` | `build-lint.py --check duplicate_ids --json --project DIR` | `duplicate_ids` |
| `doc-health-registry_sync` | `doc-health.py --check registry --json --project DIR` | `registry_sync` |
| `doc-health-links` | `doc-health.py --check links --json --project DIR` | `links` |
| `doc-health-headers` | `doc-health.py --check headers --json --project DIR` | `headers` |
| `doc-health-mojibake` | `doc-health.py --check mojibake --json --project DIR` | `mojibake` |
| `doc-obligations` | `doc-obligations.py --config DIR/doc-obligations.yaml --json --project DIR` | `doc-obligations` |

Note that `--check registry` prints the id `registry_sync`. `mojibake` is an id of both scripts: build-lint also catches double-encoded Cyrillic, doc-health only the seven symbol patterns.

The tests are in `../tests/test_gates.py`.
