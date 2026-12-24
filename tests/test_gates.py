"""Gate checks on the shipped examples (T8 and T9).

For every gate that can fail, examples/<name>/bad holds a violating project and
examples/<name>/clean a clean one. Files are stored with an extra ".example"
suffix so that the checkers of a repository holding this kit do not see them;
the test strips the suffix while copying into a temporary project.

T8: the command from the README, run on the violating project, exits non-zero and
    prints the check id.
T9: the same command on the clean project exits 0.

Every command runs as `python3 -I` with an explicit --project, from a directory
that is not the project.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

TOOLKIT = Path(__file__).resolve().parent.parent
KIT = TOOLKIT / "quality-kit"
EXAMPLES = TOOLKIT / "examples"
SUFFIX = ".example"

# (example directory, script, check id printed in the output, extra arguments)
# `{project}` is replaced with the temporary project path.
GATES = [
    ("build-lint-mojibake", "build-lint.py", "mojibake",
     ["--check", "mojibake", "--json", "--project", "{project}"]),
    ("build-lint-html_refs", "build-lint.py", "html_refs",
     ["--check", "html_refs", "--json", "--project", "{project}"]),
    ("build-lint-encoding", "build-lint.py", "encoding",
     ["--check", "encoding", "--json", "--project", "{project}"]),
    ("build-lint-tag_mismatch", "build-lint.py", "tag_mismatch",
     ["--check", "tag_mismatch", "--json", "--project", "{project}"]),
    ("build-lint-hardcoded", "build-lint.py", "hardcoded",
     ["--check", "hardcoded", "--json", "--project", "{project}"]),
    ("build-lint-duplicate_ids", "build-lint.py", "duplicate_ids",
     ["--check", "duplicate_ids", "--json", "--project", "{project}"]),
    ("doc-health-registry_sync", "doc-health.py", "registry_sync",
     ["--check", "registry", "--json", "--project", "{project}"]),
    ("doc-health-links", "doc-health.py", "links",
     ["--check", "links", "--json", "--project", "{project}"]),
    ("doc-health-headers", "doc-health.py", "headers",
     ["--check", "headers", "--json", "--project", "{project}"]),
    ("doc-health-mojibake", "doc-health.py", "mojibake",
     ["--check", "mojibake", "--json", "--project", "{project}"]),
    ("doc-obligations", "doc-obligations.py", "doc-obligations",
     ["--config", "{project}/doc-obligations.yaml", "--json", "--project", "{project}"]),
]

# Checks that only report and never change the exit code. They have no violating
# example by design; the list is here so that a new gate cannot be added to one
# side of the README table without the other.
INFORMATIONAL = ["console", "todos", "file_size", "language", "status_report"]


def materialize(source, project):
    """Copy a stored example tree into `project`, dropping the .example suffix."""
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        name = relative.name
        if name.endswith(SUFFIX):
            name = name[:-len(SUFFIX)]
        target = project / relative.parent / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(path), str(target))


def age_code_files(project):
    """doc-obligations compares modification times: make code older than its document."""
    old = time.time() - 3600
    src = project / "src"
    if src.is_dir():
        for path in src.rglob("*"):
            if path.is_file():
                os.utime(str(path), (old, old))


def run_gate(script, args, project, cwd):
    command = [sys.executable, "-I", "-X", "utf8", str(KIT / script)]
    command += [a.replace("{project}", str(project)) for a in args]
    done = subprocess.run(command, cwd=str(cwd), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=120)
    out = done.stdout.decode("utf-8", errors="replace")
    err = done.stderr.decode("utf-8", errors="replace")
    return done.returncode, out, err


def prepare(name, kind, tmp_path):
    project = tmp_path / "project"
    cwd = tmp_path / "elsewhere"
    project.mkdir()
    cwd.mkdir()
    materialize(EXAMPLES / name / kind, project)
    age_code_files(project)
    return project, cwd


def verdict(script, out):
    """(check id, ok flag) of the single check in a --json report."""
    data = json.loads(out)
    if script == "doc-obligations.py":
        return data["check"], data["ok"]
    assert len(data["checks"]) == 1
    return data["checks"][0]["check"], data["checks"][0]["ok"]


@pytest.mark.parametrize("name,script,check_id,args", GATES, ids=[g[0] for g in GATES])
def test_violating_example_fails_with_check_id(name, script, check_id, args, tmp_path):
    # T8
    project, cwd = prepare(name, "bad", tmp_path)
    code, out, err = run_gate(script, args, project, cwd)
    assert code != 0, "gate passed on a violating example:\n" + out + err
    assert check_id in out
    got_id, ok = verdict(script, out)
    assert got_id == check_id
    assert ok is False


@pytest.mark.parametrize("name,script,check_id,args", GATES, ids=[g[0] for g in GATES])
def test_clean_example_passes(name, script, check_id, args, tmp_path):
    # T9
    project, cwd = prepare(name, "clean", tmp_path)
    code, out, err = run_gate(script, args, project, cwd)
    assert code == 0, "gate failed on a clean example:\n" + out + err
    got_id, ok = verdict(script, out)
    assert got_id == check_id
    assert ok is True


def test_doc_obligations_missing_document_is_fail_status(tmp_path):
    project, cwd = prepare("doc-obligations", "bad", tmp_path)
    gate = [g for g in GATES if g[0] == "doc-obligations"][0]
    code, out, err = run_gate(gate[1], gate[3], project, cwd)
    assert code == 1
    modules = json.loads(out)["modules"]
    assert [m["status"] for m in modules] == ["fail"]
    assert modules[0]["missing_docs"]


def test_every_gate_has_both_example_trees():
    # Both directions: a directory without a row, and a row without a directory.
    on_disk = sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir())
    assert on_disk == sorted(g[0] for g in GATES)
    for name in on_disk:
        for kind in ("bad", "clean"):
            files = [p for p in (EXAMPLES / name / kind).rglob("*") if p.is_file()]
            assert files, name + "/" + kind + " is empty"


def test_stored_example_files_carry_the_suffix():
    # Anything without the suffix would be seen by the checkers of a host repository.
    for path in EXAMPLES.rglob("*"):
        if path.is_file() and path.parent != EXAMPLES:
            assert path.name.endswith(SUFFIX), str(path)


def test_gate_table_has_no_overlap_with_informational_checks():
    ids = {g[2] for g in GATES}
    assert ids.isdisjoint(INFORMATIONAL)
