#!/usr/bin/env python3
"""
Quality Gate - one command that runs the three checks and reports failures.

Runs build-lint, doc-health and (when its config exists) doc-obligations on one
project, prints only what failed to stderr. Without doc-meta/doc-registry.md,
doc-health is skipped with one SKIP line and the exit code is not affected.

Project root: --project, else the nearest parent of the current directory that
holds a .git entry, else the current directory.

Exit codes:
  0  every check ran and passed
  2  at least one check reported findings
  3  at least one check did not run (crash, timeout, unreadable output,
     missing scaffold); a "WARN <script> did not run" line names it.
     Wins over 2 when both happen: a gate that cannot run is not a pass.

Usage:
  python quality-gate.py
  python quality-gate.py --project DIR --meta-dir doc-meta --skip-dir examples
  python quality-gate.py --timeout 120
"""
import argparse
import json
import os
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_META_DIR = "doc-meta"

# build-lint checks that never fail the gate (informational)
BUILD_LINT_INFO = ("console", "todos", "file_size")
# doc-health checks that never fail the gate (informational)
DOC_HEALTH_INFO = ("language", "status_report", "stale")


def find_project_root(start):
    """Nearest parent of `start` (inclusive) holding a .git entry, else `start`."""
    start = os.path.abspath(start)
    cur = start
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return start
        cur = parent


def run_script(name, extra_args, project, timeout):
    """Run a sibling script with --json.

    Returns (parsed_json_or_None, reason_or_None). `reason` is set when the
    script did not run properly (spawn error, timeout, exit code outside 0/1,
    output that is not JSON).
    """
    script = os.path.join(SCRIPTS_DIR, name)
    cmd = [sys.executable, script, "--project", project] + extra_args + ["--json"]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            cwd=project, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return None, f"timeout after {timeout}s"
    except OSError as exc:
        return None, f"cannot start: {exc}"
    if result.returncode not in (0, 1):
        tail = (result.stderr or "").strip().splitlines()
        return None, f"exit code {result.returncode}" + (f": {tail[-1]}" if tail else "")
    try:
        return json.loads(result.stdout), None
    except ValueError:
        return None, "output is not JSON"


def main():
    parser = argparse.ArgumentParser(
        description="Run build-lint, doc-health and doc-obligations; print failures to stderr.",
        epilog="Exit codes: 0 = all passed, 2 = findings, 3 = a check did not run.",
    )
    parser.add_argument("--project", help="Project root (default: nearest parent with .git, else cwd)")
    parser.add_argument("--meta-dir", default=DEFAULT_META_DIR,
                        help="Scaffold directory inside the project (default: %(default)s)")
    parser.add_argument("--skip-dir", action="append", default=[], metavar="NAME",
                        help="Directory name to skip in build-lint and doc-health (repeatable)")
    parser.add_argument("--timeout", type=int, default=60, metavar="SECONDS",
                        help="Per-script time limit (default: %(default)s)")
    parser.add_argument("--recent", type=int, default=24, metavar="HOURS",
                        help="doc-obligations: only modules with code changed in the last N hours (default: %(default)s)")
    args = parser.parse_args()

    project = os.path.abspath(args.project) if args.project else find_project_root(os.getcwd())
    if not os.path.isdir(project):
        print(f"quality-gate: project directory not found: {project}", file=sys.stderr)
        sys.exit(3)

    skip_args = []
    for name in args.skip_dir:
        skip_args += ["--skip-dir", name]

    alerts = []
    not_run = []

    # build-lint: hard failures only (informational checks never alert)
    bl, why = run_script("build-lint.py", skip_args, project, args.timeout)
    if bl is None:
        not_run.append(f"build-lint.py ({why})")
    else:
        for check in bl.get("checks", []):
            if not check.get("ok", True) and check["check"] not in BUILD_LINT_INFO:
                count = check.get("total_problems") or check.get("total_hits") or check.get("files_with_issues", 0)
                alerts.append(f"build-lint/{check['check']}: {count} issues")

    # doc-health: needs <meta-dir>/doc-registry.md. A project without the default
    # scaffold skips it; a --meta-dir named explicitly must exist.
    registry = os.path.join(project, args.meta_dir, "doc-registry.md")
    if os.path.normpath(args.meta_dir) == DEFAULT_META_DIR and not os.path.lexists(registry):
        print(f"SKIP doc-health.py: no {DEFAULT_META_DIR}/doc-registry.md", file=sys.stderr)
        dh, why = {}, None
    else:
        dh, why = run_script("doc-health.py", skip_args + ["--meta-dir", args.meta_dir], project, args.timeout)
    if dh is None:
        not_run.append(f"doc-health.py ({why})")
    else:
        for check in dh.get("checks", []):
            if not check.get("ok", True) and check["check"] not in DOC_HEALTH_INFO:
                alerts.append(f"doc-health/{check['check']}: FAIL")

    # doc-obligations: code -> doc freshness; optional, runs when its config exists
    obl_config = os.path.join(project, args.meta_dir, "doc-obligations.yaml")
    if os.path.exists(obl_config):
        obl, why = run_script(
            "doc-obligations.py",
            ["--config", obl_config, "--recent", str(args.recent)],
            project, args.timeout,
        )
        if obl is None:
            not_run.append(f"doc-obligations.py ({why})")
        elif not obl.get("ok", True):
            for mod in obl.get("modules", []):
                if mod["status"] != "ok":
                    alerts.append(f"doc-obligations/{mod['module']}: {'; '.join(mod['issues'])}")

    for item in not_run:
        print(f"WARN {item} did not run", file=sys.stderr)
    if alerts:
        print("Quality gate: " + "; ".join(alerts), file=sys.stderr)
    if not_run:
        sys.exit(3)
    if alerts:
        sys.exit(2)


if __name__ == "__main__":
    main()
