"""Decoupling checks for the quality kit copy (T15 and its neighbours).

1. No file under toolkit/ contains the two banned words (the scaffold directory
   name of the source project and its root-marker file name).
2. Every kit script answers `--help` with exit code 0 when started from an empty
   directory with `python3 -I`.
3. doc-health runs against a temporary project that holds only the template
   scaffold `doc-meta/`; without the scaffold it fails with exit code 2 and a
   message, not a traceback.

The banned words are built from two halves below so this file does not contain
them itself.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

TOOLKIT = Path(__file__).resolve().parent.parent
KIT = TOOLKIT / "quality-kit"

SCRIPTS = ["build-lint.py", "doc-health.py", "quality-gate.py", "doc-obligations.py"]

BANNED = [
    "DOC_" + "SYSTEM",
    "CLAUDE" + ".md",
    # internal-only names that lived in the source scripts
    "client" + "_checks",
    "doc" + "_index",
    "signal" + "-ticker",
]


def _run(args, cwd):
    return subprocess.run(
        [sys.executable, "-I"] + [str(a) for a in args],
        cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60,
    )


def test_banned_words_absent_from_toolkit():
    hits = []
    for path in sorted(TOOLKIT.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        text = path.read_bytes().decode("utf-8", errors="ignore").lower()
        for word in BANNED:
            if word.lower() in text:
                hits.append(f"{path.relative_to(TOOLKIT).as_posix()}: {word}")
        name = path.name.lower()
        for word in BANNED:
            if word.lower() in name:
                hits.append(f"{path.relative_to(TOOLKIT).as_posix()}: (name) {word}")
    assert hits == [], "banned words found:\n" + "\n".join(hits)


def test_help_exits_zero_in_empty_directory(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    for name in SCRIPTS:
        proc = _run([KIT / name, "--help"], cwd=empty)
        assert proc.returncode == 0, f"{name} --help -> {proc.returncode}\n{proc.stderr}"
        assert "usage" in proc.stdout.lower(), f"{name} --help printed no usage"
        assert "Traceback" not in proc.stderr
    assert list(empty.iterdir()) == [], "--help must not create files"


def test_doc_health_help_without_scaffold_or_git(tmp_path):
    # T15, part 1: no scaffold, no .git, no root marker anywhere in the cwd.
    proc = _run([KIT / "doc-health.py", "--help"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "--project" in proc.stdout
    assert "--meta-dir" in proc.stdout


def test_doc_health_project_with_scaffold(tmp_path):
    # T15, part 2: --project <tmp> with the scaffold template copied in as doc-meta/.
    project = tmp_path / "proj"
    project.mkdir()
    shutil.copytree(KIT / "templates" / "doc-meta", project / "doc-meta")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    proc = _run([KIT / "doc-health.py", "--project", project, "--json"], cwd=elsewhere)
    assert "Traceback" not in proc.stderr, proc.stderr
    data = json.loads(proc.stdout)
    ids = {c["check"] for c in data["checks"]}
    assert {"registry_sync", "links", "headers", "mojibake"} <= ids
    failing = [c["check"] for c in data["checks"] if not c.get("ok", True)]
    assert failing == [], f"template scaffold must be clean, failing: {failing}"
    assert proc.returncode == 0


def test_doc_health_without_scaffold_exits_2_with_message(tmp_path):
    project = tmp_path / "bare"
    project.mkdir()
    proc = _run([KIT / "doc-health.py", "--project", project], cwd=tmp_path)
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr
    assert "doc-registry.md" in proc.stderr


def test_doc_health_missing_project_exits_2(tmp_path):
    proc = _run([KIT / "doc-health.py", "--project", tmp_path / "nope"], cwd=tmp_path)
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr


def test_build_lint_default_root_is_cwd_not_script_location(tmp_path):
    # The default root must follow the current directory (no .git here -> cwd),
    # never the directory above the kit.
    project = tmp_path / "proj"
    project.mkdir()
    (project / "note.md").write_text("clean text\n", encoding="utf-8")
    proc = _run([KIT / "build-lint.py", "--check", "mojibake", "--json"], cwd=project)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["checks"][0]["check"] == "mojibake"
    assert data["checks"][0]["ok"] is True
