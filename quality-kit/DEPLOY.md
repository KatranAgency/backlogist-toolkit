# Quality Kit: deploy guide

Purpose: install the quality kit into a project and wire it to git
Audience: developers adding the kit to a repository
Status: active
Created: 2026-12-24
Updated: 2026-12-24
Related: templates/doc-meta/doc-standard.md

The kit is four stdlib-only Python scripts, a git pre-commit hook and a small
documentation scaffold. There is nothing to `pip install`.

## Requirements

- Python 3.10 or newer (`python3 --version`).
- git, for the pre-commit hook only. The scripts also run on a plain directory.
- No network access, no third-party packages.

## Layout

Copy the whole `quality-kit/` directory into the root of the project you want to check:

```
your-project/
  quality-kit/
    build-lint.py
    doc-health.py
    quality-gate.py
    doc-obligations.py
    hooks/pre-commit, install-hooks.bat, run-checks.bat, setup.bat
    templates/doc-meta/        scaffold, copied in step 2
  doc-meta/                    scaffold in your project (step 2)
```

## Step 1: check that the scripts start

From any directory:

```
python3 quality-kit/build-lint.py --help
python3 quality-kit/doc-health.py --help
python3 quality-kit/quality-gate.py --help
python3 quality-kit/doc-obligations.py --help
```

Each prints its usage and exits with code 0. None of them needs a scaffold, a
project or a git repository for `--help`.

## Step 2: create the documentation scaffold

doc-health reads a registry of tracked documents from a scaffold directory inside
the project. Copy the template (default name `doc-meta`):

```
cp -r quality-kit/templates/doc-meta ./doc-meta
```

On Windows, `quality-kit\hooks\setup.bat` does this step, installs the hook and runs
a baseline.

The scaffold directory name is a parameter. To use another name, rename the
directory, edit the four paths in `doc-registry.md`, and pass `--meta-dir NAME` to
doc-health and quality-gate (hook: `QUALITY_META_DIR=NAME`).

Which scaffold file is read by what:

| File | Read by | Required |
|------|---------|----------|
| doc-registry.md | doc-health (registry_sync, status_report, stale) | yes, for the checks that use the registry |
| doc-dependencies.md | doc-health `--fix`, only when it adds missing headers | no |
| doc-standard.md | nothing in code; the written header rules | no |
| doc-obligations.yaml | doc-obligations, and quality-gate when the file exists | no |

Without `doc-registry.md`, a full doc-health run exits with code 2 and a message
that names the expected path. Single checks that do not use the registry
(`--check links`, `--check headers`, `--check mojibake`, `--check language`) run
without it.

## Step 3: first run

```
python3 quality-kit/build-lint.py
python3 quality-kit/doc-health.py
python3 quality-kit/quality-gate.py
```

The project root is `--project DIR` if given, otherwise the nearest parent of the
current directory that contains `.git`, otherwise the current directory. Run from
inside the repository, or pass `--project`.

Expect doc-health to report registry_sync findings on a fresh project: every
tracked file must be listed in `doc-meta/doc-registry.md`. `doc-health --fix` adds
the missing rows; review them before committing.

To leave directories out (for example intentionally broken sample files), pass
`--skip-dir NAME`, once per name, to build-lint, doc-health or quality-gate.

## Step 4: install the pre-commit hook

Linux and macOS, from the repository root:

```
cp quality-kit/hooks/pre-commit .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

Windows: run `quality-kit\hooks\install-hooks.bat`.

What the hook does on every commit:

- Runs build-lint. Any failing check blocks the commit (exit code 1, the line
  `BLOCKED` is printed). If build-lint does not run (no `python3`, script missing,
  no output), the commit is blocked as well; a gate that cannot run is not a pass.
- Runs doc-health. Findings print a warning and never block. A doc-health run that
  fails to start prints a warning.
- Informational checks (console, todos, file_size, language, status_report, stale)
  never block.

Environment variables read by the hook, all optional:

| Variable | Default | Meaning |
|----------|---------|---------|
| QUALITY_KIT_DIR | `<repo root>/quality-kit` | where the scripts live |
| QUALITY_META_DIR | `doc-meta` | scaffold directory name |
| QUALITY_SKIP_DIRS | empty | space-separated directory names to skip |

The hook calls `python3`. Plain `python` is used only when it reports Python 3. On
Windows, make sure `python3` or a Python 3 `python` is on the PATH of Git Bash.

To bypass the hook once, use `git commit --no-verify`.

## Exit codes

| Script | 0 | 1 | 2 | 3 |
|--------|---|---|---|---|
| build-lint.py | all checks pass | a check failed | bad input (project directory missing) | - |
| doc-health.py | all checks pass | a check failed | bad input (project or registry missing) | - |
| doc-obligations.py | all obligations met | warning or failure found | - | - |
| quality-gate.py | all passed | - | findings | a check did not run |

quality-gate prints `WARN <script> did not run` to stderr when a script crashes,
times out, or prints something that is not JSON. Use `--timeout SECONDS` for large
projects (default 60).

## Upgrading

Replace the contents of `quality-kit/` with the new copy. Your `doc-meta/` directory
is never touched by the kit. Re-run Step 1.

## Troubleshooting

- `doc-health: cannot read .../doc-registry.md`: the scaffold is missing or the
  `--meta-dir` name does not match. Redo Step 2.
- build-lint scans too much: it walks the file system and does not read
  `.gitignore`. Add `--skip-dir NAME` for generated directories. It already skips
  `_archive`, `node_modules`, `__pycache__`, `output`, `fixtures` and every
  directory whose name starts with a dot.
- Output shows garbled characters on Windows: the scripts switch stdout to UTF-8
  themselves; if the terminal still garbles text, run `chcp 65001` first.
- The hook does nothing: confirm `.git/hooks/pre-commit` exists and is executable,
  and that `git config core.hooksPath` is not pointing somewhere else.
