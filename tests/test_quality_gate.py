"""quality-gate.py on a project without the documentation scaffold.

A project that never set up doc-meta/ gets one neutral line for doc-health, not
a "did not run" warning. A --meta-dir that was asked for by name and is missing
still counts as a check that did not run, so a typo cannot switch the check off.
"""
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "quality-kit"
SKIP_LINE = "SKIP doc-health.py: no doc-meta/doc-registry.md"
CLEAN_PAGE = '<html><body><p id="a">x</p></body></html>\n'
DUPLICATE_PAGE = '<html><body><p id="a">x</p><p id="a">y</p></body></html>\n'


def gate(project, *args):
    command = [sys.executable, "-I", "-X", "utf8", str(KIT / "quality-gate.py"),
               "--project", str(project)] + list(args)
    done = subprocess.run(command, cwd=str(project), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=120)
    return done.returncode, done.stderr.decode("utf-8", errors="replace").splitlines()


def test_missing_registry_is_skipped_with_one_line(tmp_path):
    (tmp_path / "page.html").write_text(CLEAN_PAGE, encoding="utf-8")
    code, lines = gate(tmp_path)
    assert (code, lines) == (0, [SKIP_LINE])


def test_missing_registry_keeps_the_findings_exit_code(tmp_path):
    (tmp_path / "page.html").write_text(DUPLICATE_PAGE, encoding="utf-8")
    code, lines = gate(tmp_path)
    assert code == 2
    assert lines == [SKIP_LINE, "Quality gate: build-lint/duplicate_ids: 1 issues"]


def test_named_meta_dir_without_registry_did_not_run(tmp_path):
    (tmp_path / "page.html").write_text(CLEAN_PAGE, encoding="utf-8")
    code, lines = gate(tmp_path, "--meta-dir", "docs-meta")
    assert code == 3
    assert any(line.startswith("WARN doc-health.py") for line in lines)


def test_present_registry_runs_doc_health(tmp_path):
    (tmp_path / "doc-meta").mkdir()
    (tmp_path / "doc-meta" / "doc-registry.md").write_text("# Registry\n", encoding="utf-8")
    (tmp_path / "note.md").write_text("[gone](missing.md)\n", encoding="utf-8")
    code, lines = gate(tmp_path)
    assert code == 2
    assert SKIP_LINE not in lines
    assert any("doc-health/links" in line for line in lines)
