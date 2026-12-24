#!/usr/bin/env python3
"""
Build Lint - pre-build quality checks for code and text files.

Nine check groups:
  1. mojibake:       encoding corruption (CP1251 symbols + double-encoded UTF-8)
  2. html_refs:      dead asset references (src/href to non-existent local files)
  3. encoding:       BOM, non-UTF-8 files, mixed line endings
  4. tag_mismatch:   unclosed/extra HTML tags (stack-based parser)
  5. console:        leftover console.log/debugger in JS (informational)
  6. todos:          TODO/FIXME/HACK counter (informational)
  7. hardcoded:      localhost, hardcoded tokens/keys
  8. duplicate_ids:  duplicate id attributes in HTML
  9. file_size:      files over 700 lines (informational)

Auto-fix: mojibake + encoding. The rest is detect-only.

Project root: --project, else the nearest parent of the current directory
that holds a .git entry, else the current directory.

Exit code: 0 when every check passes, 1 when any check fails, 2 on bad input.

Usage:
  python build-lint.py                   # run all checks
  python build-lint.py --check mojibake  # run one check
  python build-lint.py --fix             # auto-fix mojibake + encoding
  python build-lint.py --fix --dry-run   # show what would be fixed
  python build-lint.py --json            # output as JSON
  python build-lint.py --project DIR --skip-dir examples
"""
from __future__ import annotations

import os
import re
import sys
import json
import argparse
from pathlib import Path
from datetime import datetime

# Force UTF-8 output on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── Config ──────────────────────────────────────────────────────────

PROJECT_ROOT = Path.cwd()  # resolved lazily in main(): --project, then .git, then cwd


def _find_project_root(start: Path) -> Path:
    """Nearest parent of `start` (inclusive) holding a .git entry, else `start`."""
    start = start.resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return start


SKIP_DIRS = {
    "_archive", "node_modules", ".git", "__pycache__",
    # Generated artifacts are not source; build-lint walks the filesystem
    # directly (it does not read .gitignore).
    "output",
    # Test fixtures are deliberately-shaped INPUT data, not source: an
    # intentionally non-UTF8 file would fail the encoding check on every run.
    "fixtures",
}

# File types to scan for code quality
CODE_EXTENSIONS = {".html", ".js", ".css"}

# File types to scan for mojibake (broader — same as doc-health)
MOJIBAKE_EXTENSIONS = {".html", ".js", ".css", ".md", ".yaml", ".yml"}

# Known CP1251 mojibake patterns: corrupted → correct (Unicode escapes)
# Same map as doc-health.py — UTF-8 bytes misread as Windows-1251/CP1252
MOJIBAKE_MAP = {
    "\u0432\u2020\u201c": "\u2193",   # в†" → ↓
    "\u0432\u045a\u201c": "\u2713",   # вњ" → ✓
    "\u0432\u0402\u0443": "\u2022",   # вЂу → •  (bullet)
    "\u0432\u045a\u0401": "\u2728",   # вњЁ → ✨
    "\u0432\u2020\u2019": "\u2192",   # в†' → →
    "\u0432\u0402\u201c": "\u2014",   # вЂ" → —  (em dash)
    "\u0432\u0402\u2122": "\u2019",   # вЂ™ → '  (right quote)
}

# Regex: 3+ consecutive pairs of (Р|С)(any char) — double-encoded UTF-8 signature
# In double-encoded text, UTF-8 bytes D0/D1 become Р/С when misread as CP1251
DOUBLE_ENC_RE = re.compile(r'(?:[\u0420\u0421].){3,}')

# HTML attribute patterns for reference checking
# Captures optional : prefix (Alpine.js dynamic binding) and the value
ATTR_REF_RE = re.compile(
    r'''(:?)(?:src|href)\s*=\s*["']([^"']+)["']''',
    re.IGNORECASE,
)

# Prefixes that indicate external/special URLs (skip these)
EXTERNAL_PREFIXES = (
    "http://", "https://", "//", "data:", "javascript:",
    "#", "mailto:", "tel:", "blob:", "file://",
)

# Pattern for JS expressions used in Alpine.js bindings (:href="variable.prop")
JS_EXPR_RE = re.compile(r'^[a-zA-Z_$][\w$.]*(?:\(.*\))?$')


# ── Helpers ─────────────────────────────────────────────────────────

def iter_files(root: Path, extensions: set[str]):
    """Yield (filepath, rel_path) for all files matching extensions."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext not in extensions:
                continue
            filepath = Path(dirpath) / fname
            rel_path = str(filepath.relative_to(root)).replace("\\", "/")
            yield filepath, rel_path


def try_recover_double_encoded(garbled: str):  # -> Optional[str]
    """Try to recover double-encoded UTF-8 text.

    Pattern: original UTF-8 bytes were misread as CP1251, producing garbled Cyrillic.
    Fix: encode garbled text as CP1251 (back to original bytes), decode as UTF-8.
    """
    try:
        recovered = garbled.encode("cp1251").decode("utf-8")
        # Verify: result should be mostly Cyrillic
        cyr_count = sum(1 for c in recovered if "\u0400" <= c <= "\u04ff")
        if cyr_count >= max(1, len(recovered) * 0.4):
            return recovered
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return None


# ── 1. Mojibake ─────────────────────────────────────────────────────

def check_mojibake() -> dict:
    """Scan code files for encoding corruption: CP1251 symbol patterns + double-encoded UTF-8."""
    issues = []
    total_scanned = 0

    for filepath, rel_path in iter_files(PROJECT_ROOT, MOJIBAKE_EXTENSIONS):
        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        total_scanned += 1
        file_hits = []

        for i, line in enumerate(text.splitlines(), 1):
            # Type A: CP1251 symbol mojibake (arrows, bullets, dashes)
            for pattern, replacement in MOJIBAKE_MAP.items():
                if pattern in line:
                    file_hits.append({
                        "line": i,
                        "type": "cp1251_symbol",
                        "pattern": pattern,
                        "replacement": replacement,
                        "context": line.strip()[:80],
                    })

            # Type B: Double-encoded UTF-8 (Russian text garbled as РљР°СЃС‚...)
            for m in DOUBLE_ENC_RE.finditer(line):
                garbled = m.group()
                recovered = try_recover_double_encoded(garbled)
                if recovered:
                    file_hits.append({
                        "line": i,
                        "type": "double_encoded",
                        "pattern": garbled[:40] + ("..." if len(garbled) > 40 else ""),
                        "replacement": recovered[:40] + ("..." if len(recovered) > 40 else ""),
                        "full_garbled": garbled,
                        "full_recovered": recovered,
                        "context": line.strip()[:80],
                    })

        if file_hits:
            issues.append({
                "file": rel_path,
                "hits": file_hits,
            })

    return {
        "check": "mojibake",
        "issues": issues,
        "total_scanned": total_scanned,
        "files_with_issues": len(issues),
        "total_hits": sum(len(i["hits"]) for i in issues),
        "ok": len(issues) == 0,
    }


def fix_mojibake(issues: list[dict], dry_run: bool = False) -> dict:
    """Fix mojibake: replace CP1251 patterns and double-encoded text."""
    fixed = []

    for issue in issues:
        filepath = PROJECT_ROOT / issue["file"].replace("/", os.sep)
        if not filepath.exists():
            continue

        text = filepath.read_text(encoding="utf-8")
        new_text = text
        replacements = 0

        # Fix Type A: CP1251 symbol patterns
        for hit in issue["hits"]:
            if hit["type"] == "cp1251_symbol":
                count = new_text.count(hit["pattern"])
                if count > 0:
                    new_text = new_text.replace(hit["pattern"], hit["replacement"])
                    replacements += count

        # Fix Type B: Double-encoded UTF-8
        # Process line by line to handle double-encoded spans precisely
        for hit in issue["hits"]:
            if hit["type"] == "double_encoded":
                garbled = hit["full_garbled"]
                recovered = hit["full_recovered"]
                if garbled in new_text:
                    new_text = new_text.replace(garbled, recovered)
                    replacements += 1

        if replacements > 0:
            if not dry_run:
                filepath.write_text(new_text, encoding="utf-8")
            fixed.append({
                "file": issue["file"],
                "replacements": replacements,
            })

    return {"fixed": fixed}


# ── 2. HTML References ──────────────────────────────────────────────

def get_resolve_base(filepath: Path) -> Path:
    """Get the base directory for resolving relative refs.

    Partials/components are loaded into parent pages, so their refs
    are resolved from the parent page's directory (one level up).
    """
    parent_dir_name = filepath.parent.name.lower()
    if parent_dir_name in ("partials", "components"):
        return filepath.parent.parent
    return filepath.parent


def check_html_refs() -> dict:
    """Check src/href attributes in HTML files for dead local references."""
    issues = []
    total_refs = 0

    for filepath, rel_path in iter_files(PROJECT_ROOT, {".html"}):
        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        file_issues = []
        resolve_base = get_resolve_base(filepath)

        for i, line in enumerate(text.splitlines(), 1):
            for m in ATTR_REF_RE.finditer(line):
                is_dynamic = m.group(1) == ":"
                ref = m.group(2).strip()

                # Skip Alpine.js dynamic bindings (:href="expr", :src="expr")
                if is_dynamic:
                    continue

                # Skip external and special URLs
                if any(ref.startswith(p) for p in EXTERNAL_PREFIXES):
                    continue

                # Skip template expressions (Alpine.js, Jinja, etc.)
                if "${" in ref or "{{" in ref or ref.startswith("x-"):
                    continue

                # Skip JS expressions in regular attributes (variable.property, func())
                if JS_EXPR_RE.match(ref):
                    continue

                # Strip query parameters and fragments before resolving
                ref_clean = ref.split("?")[0].split("#")[0]
                if not ref_clean:
                    continue

                total_refs += 1

                # Resolve relative to base directory (handles partials)
                target = (resolve_base / ref_clean).resolve()

                if not target.exists():
                    file_issues.append({
                        "line": i,
                        "ref": ref,
                        "context": line.strip()[:80],
                    })

        if file_issues:
            issues.append({
                "file": rel_path,
                "dead_refs": file_issues,
            })

    return {
        "check": "html_refs",
        "issues": issues,
        "total_refs": total_refs,
        "files_with_issues": len(issues),
        "total_dead": sum(len(i["dead_refs"]) for i in issues),
        "ok": len(issues) == 0,
    }


# html_refs has no auto-fix — dead references need human judgment


# ── 3. Encoding ─────────────────────────────────────────────────────

def check_encoding() -> dict:
    """Check files for encoding issues: BOM, non-UTF-8, mixed line endings."""
    issues = []
    total_scanned = 0
    all_extensions = CODE_EXTENSIONS | {".md", ".yaml", ".yml"}

    for filepath, rel_path in iter_files(PROJECT_ROOT, all_extensions):
        total_scanned += 1
        file_issues = []

        # Read raw bytes
        try:
            raw = filepath.read_bytes()
        except OSError:
            continue

        # Check 3a: UTF-8 BOM
        if raw[:3] == b"\xef\xbb\xbf":
            file_issues.append({
                "type": "bom",
                "detail": "UTF-8 BOM detected (3 bytes at start)",
            })

        # Check 3b: Valid UTF-8?
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            file_issues.append({
                "type": "non_utf8",
                "detail": f"Not valid UTF-8: {e}",
            })
            if file_issues:
                issues.append({"file": rel_path, "problems": file_issues})
            continue  # can't check line endings if decode fails

        # Check 3c: Mixed line endings
        has_crlf = b"\r\n" in raw
        # Check for lone \n (not preceded by \r)
        has_lf = bool(re.search(rb"(?<!\r)\n", raw))

        if has_crlf and has_lf:
            crlf_count = raw.count(b"\r\n")
            lf_count = len(re.findall(rb"(?<!\r)\n", raw))
            file_issues.append({
                "type": "mixed_eol",
                "detail": f"Mixed line endings: {crlf_count} CRLF + {lf_count} LF",
                "crlf_count": crlf_count,
                "lf_count": lf_count,
            })

        if file_issues:
            issues.append({"file": rel_path, "problems": file_issues})

    return {
        "check": "encoding",
        "issues": issues,
        "total_scanned": total_scanned,
        "files_with_issues": len(issues),
        "ok": len(issues) == 0,
    }


def fix_encoding(issues: list[dict], dry_run: bool = False) -> dict:
    """Fix encoding issues: strip BOM, normalize line endings to LF."""
    fixed = []

    for issue in issues:
        filepath = PROJECT_ROOT / issue["file"].replace("/", os.sep)
        if not filepath.exists():
            continue

        raw = filepath.read_bytes()
        new_raw = raw
        fixes_applied = []

        for problem in issue["problems"]:
            if problem["type"] == "bom":
                if new_raw[:3] == b"\xef\xbb\xbf":
                    new_raw = new_raw[3:]
                    fixes_applied.append("stripped BOM")

            elif problem["type"] == "mixed_eol":
                # Normalize all line endings to LF
                new_raw = new_raw.replace(b"\r\n", b"\n")
                fixes_applied.append("normalized line endings to LF")

            # non_utf8 is not auto-fixable

        if fixes_applied and new_raw != raw:
            if not dry_run:
                filepath.write_bytes(new_raw)
            fixed.append({
                "file": issue["file"],
                "fixes": fixes_applied,
            })

    return {"fixed": fixed}


# ── 4. Tag Mismatch ─────────────────────────────────────────────────

VOID_ELEMENTS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
    # SVG elements commonly written as <path d="..."></path>
    "path", "circle", "rect", "line", "polyline", "polygon", "use", "ellipse",
}

# Match opening and closing tags across multiple lines
TAG_RE = re.compile(r'<([a-zA-Z][\w-]*)\b[^>]*/?>|</([a-zA-Z][\w-]*)\s*>', re.DOTALL)


def _blank_preserving_lines(text: str, pattern) -> str:
    """Replace regex matches with whitespace, preserving newline count."""
    def _repl(m):
        return '\n' * m.group().count('\n')
    return pattern.sub(_repl, text)


def _strip_nested(text: str, tag: str) -> str:
    """Strip all (possibly nested) <tag>...</tag> blocks, preserving line count."""
    pattern = re.compile(rf'<{tag}\b[^>]*>|</{tag}\s*>', re.IGNORECASE)
    depth = 0
    ranges = []  # (start, end) ranges to blank out
    start = None
    for m in pattern.finditer(text):
        if m.group().startswith('</'):
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    ranges.append((start, m.end()))
                    start = None
        else:
            if depth == 0:
                start = m.start()
            depth += 1
    # Blank out ranges in reverse order, preserving newlines
    result = text
    for s, e in reversed(ranges):
        chunk = result[s:e]
        result = result[:s] + '\n' * chunk.count('\n') + result[e:]
    return result


# Directories that contain HTML fragments (not full documents)
PARTIAL_DIRS = {"partials", "components"}


def check_tag_mismatch() -> dict:
    """Check HTML files for unclosed or extra closing tags (stack-based).
    Skips partials/components (fragments by design)."""
    issues = []

    for filepath, rel_path in iter_files(PROJECT_ROOT, {".html"}):
        # Skip partial/component fragments — they're incomplete by design
        if filepath.parent.name.lower() in PARTIAL_DIRS:
            continue

        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        # Strip comments, script/style/svg — preserve line count for correct numbering
        clean = _blank_preserving_lines(text, re.compile(r'<!--[\s\S]*?-->'))
        clean = _blank_preserving_lines(clean, re.compile(r'<script\b[^>]*>[\s\S]*?</script>'))
        clean = _blank_preserving_lines(clean, re.compile(r'<style\b[^>]*>[\s\S]*?</style>'))
        clean = _blank_preserving_lines(clean, re.compile(r'<svg\b[^>]*>[\s\S]*?</svg>'))
        # Strip nested <template> blocks (Alpine.js x-if/x-for)
        clean = _strip_nested(clean, 'template')

        # Build line-number lookup from character offsets
        line_starts = [0]
        for i, ch in enumerate(clean):
            if ch == '\n':
                line_starts.append(i + 1)

        def pos_to_line(pos):
            lo, hi = 0, len(line_starts) - 1
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if line_starts[mid] <= pos:
                    lo = mid
                else:
                    hi = mid - 1
            return lo + 1  # 1-based

        stack = []  # [(tag, line)]
        file_issues = []

        for m in TAG_RE.finditer(clean):
            open_tag = m.group(1)
            close_tag = m.group(2)
            line_num = pos_to_line(m.start())

            if open_tag:
                tag = open_tag.lower()
                if tag in VOID_ELEMENTS:
                    continue
                # Skip self-closing like <div />
                if m.group(0).rstrip().endswith("/>"):
                    continue
                stack.append((tag, line_num))

            elif close_tag:
                tag = close_tag.lower()
                if tag in VOID_ELEMENTS:
                    continue
                if stack and stack[-1][0] == tag:
                    stack.pop()
                elif any(s[0] == tag for s in stack):
                    # Close tag exists deeper — pop until found (implicit close)
                    while stack and stack[-1][0] != tag:
                        unclosed = stack.pop()
                        file_issues.append({
                            "line": unclosed[1],
                            "type": "unclosed",
                            "tag": unclosed[0],
                        })
                    if stack:
                        stack.pop()
                else:
                    file_issues.append({
                        "line": line_num,
                        "type": "extra_close",
                        "tag": tag,
                    })

        # Remaining on stack = unclosed
        for tag, line in stack:
            file_issues.append({"line": line, "type": "unclosed", "tag": tag})

        if file_issues:
            issues.append({"file": rel_path, "problems": file_issues[:20]})

    return {
        "check": "tag_mismatch",
        "issues": issues,
        "files_with_issues": len(issues),
        "total_problems": sum(len(i["problems"]) for i in issues),
        "ok": len(issues) == 0,
    }


# ── 5. Console/Debugger ─────────────────────────────────────────────

CONSOLE_RE = re.compile(r'\bconsole\.(log|warn|error|debug|info|trace)\s*\(')
DEBUGGER_RE = re.compile(r'\bdebugger\b')


def check_console() -> dict:
    """Detect leftover console.log/debugger in JS files."""
    issues = []

    for filepath, rel_path in iter_files(PROJECT_ROOT, {".js"}):
        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        # Skip test files and logger.js
        if "-test.js" in rel_path or "logger.js" in rel_path:
            continue

        hits = []
        for i, line in enumerate(text.splitlines(), 1):
            if CONSOLE_RE.search(line):
                hits.append({"line": i, "type": "console", "context": line.strip()[:60]})
            if DEBUGGER_RE.search(line):
                hits.append({"line": i, "type": "debugger", "context": line.strip()[:60]})

        if hits:
            issues.append({"file": rel_path, "hits": hits})

    return {
        "check": "console",
        "issues": issues,
        "files_with_issues": len(issues),
        "total_hits": sum(len(i["hits"]) for i in issues),
        "ok": True,  # informational — console is ok during dev
    }


# ── 6. TODOs/FIXMEs ─────────────────────────────────────────────────

TODO_RE = re.compile(r'\b(TODO|FIXME|HACK|XXX)\b', re.IGNORECASE)


def check_todos() -> dict:
    """Count TODO/FIXME/HACK markers as tech debt tracker."""
    issues = []
    by_type = {}

    for filepath, rel_path in iter_files(PROJECT_ROOT, CODE_EXTENSIONS | {".md"}):
        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        hits = []
        for i, line in enumerate(text.splitlines(), 1):
            for m in TODO_RE.finditer(line):
                marker = m.group(1).upper()
                hits.append({"line": i, "marker": marker, "context": line.strip()[:60]})
                by_type[marker] = by_type.get(marker, 0) + 1

        if hits:
            issues.append({"file": rel_path, "hits": hits})

    return {
        "check": "todos",
        "issues": issues,
        "by_type": by_type,
        "total": sum(by_type.values()),
        "ok": True,  # informational
    }


# ── 7. Hardcoded URLs ───────────────────────────────────────────────

HARDCODED_RE = re.compile(
    r'(?:localhost|127\.0\.0\.1|0\.0\.0\.0)'
    r'|(?:api[_-]?key|api[_-]?secret|password|token)\s*[:=]\s*["\'][^"\']{8,}["\']',
    re.IGNORECASE,
)


HARDCODED_SKIP = {"simulator", "mock", "test", "spec", "fixture"}


def check_hardcoded() -> dict:
    """Detect hardcoded localhost/tokens in code files."""
    issues = []

    for filepath, rel_path in iter_files(PROJECT_ROOT, CODE_EXTENSIONS):
        # Skip test/mock/simulator files — they have intentional dummy data
        stem = filepath.stem.lower().replace("-", " ").replace("_", " ")
        if any(skip in stem for skip in HARDCODED_SKIP):
            continue

        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        hits = []
        for i, line in enumerate(text.splitlines(), 1):
            # Skip comments
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
                continue
            for m in HARDCODED_RE.finditer(line):
                hits.append({"line": i, "match": m.group()[:40], "context": stripped[:60]})

        if hits:
            issues.append({"file": rel_path, "hits": hits})

    return {
        "check": "hardcoded",
        "issues": issues,
        "files_with_issues": len(issues),
        "total_hits": sum(len(i["hits"]) for i in issues),
        "ok": len(issues) == 0,
    }


# ── 8. Duplicate IDs ────────────────────────────────────────────────

ID_RE = re.compile(r'\bid\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)


def check_duplicate_ids() -> dict:
    """Find duplicate id attributes within single HTML files."""
    issues = []

    for filepath, rel_path in iter_files(PROJECT_ROOT, {".html"}):
        try:
            text = filepath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        # Skip dynamic IDs (Alpine.js :id="expr")
        seen = {}  # id -> [line numbers]
        for i, line in enumerate(text.splitlines(), 1):
            for m in ID_RE.finditer(line):
                # Check it's not a dynamic binding
                start = m.start()
                if start > 0 and line[start - 1] == ':':
                    continue
                id_val = m.group(1)
                if id_val not in seen:
                    seen[id_val] = []
                seen[id_val].append(i)

        dupes = {k: v for k, v in seen.items() if len(v) > 1}
        if dupes:
            issues.append({
                "file": rel_path,
                "duplicates": [{"id": k, "lines": v} for k, v in dupes.items()],
            })

    return {
        "check": "duplicate_ids",
        "issues": issues,
        "files_with_issues": len(issues),
        "total_dupes": sum(len(i["duplicates"]) for i in issues),
        "ok": len(issues) == 0,
    }


# ── 9. File Size ───────────────────────────────────────────────────

FILE_SIZE_EXTENSIONS = {".html", ".js", ".py"}
FILE_SIZE_THRESHOLD = 700  # lines
# File stems to skip: auto-generated or intentionally large (empty by default)
FILE_SIZE_SKIP = set()


def check_file_size() -> dict:
    """Detect files exceeding line count threshold (AI context risk)."""
    issues = []
    total_scanned = 0

    for filepath, rel_path in iter_files(PROJECT_ROOT, FILE_SIZE_EXTENSIONS):
        # Skip known large files that are auto-generated or mock data
        if filepath.stem.lower().replace("-", "_") in {s.replace("-", "_") for s in FILE_SIZE_SKIP}:
            continue

        try:
            line_count = sum(1 for _ in filepath.open(encoding="utf-8", errors="replace"))
        except OSError:
            continue

        total_scanned += 1

        if line_count > FILE_SIZE_THRESHOLD:
            issues.append({
                "file": rel_path,
                "lines": line_count,
                "threshold": FILE_SIZE_THRESHOLD,
            })

    # Sort by line count descending
    issues.sort(key=lambda x: x["lines"], reverse=True)

    return {
        "check": "file_size",
        "issues": issues,
        "total_scanned": total_scanned,
        "files_over_threshold": len(issues),
        "ok": True,  # informational — never fails
    }


# ── Fix Orchestrator ────────────────────────────────────────────────

def run_fixes(results: list[dict], dry_run: bool = False) -> list[dict]:
    """Run auto-fix for all fixable checks."""
    fix_reports = []

    for result in results:
        check = result["check"]

        if check == "mojibake" and result["issues"]:
            report = fix_mojibake(result["issues"], dry_run=dry_run)
            report["check"] = "mojibake"
            fix_reports.append(report)

        elif check == "encoding" and result["issues"]:
            report = fix_encoding(result["issues"], dry_run=dry_run)
            report["check"] = "encoding"
            fix_reports.append(report)

        # html_refs: no auto-fix

    return fix_reports


# ── Output ──────────────────────────────────────────────────────────

def print_text_report(results, fix_reports=None):  # type: (list, list) -> None
    """Print human-readable report."""
    print("=" * 60)
    print("  BUILD LINT — Pre-build Quality Check")
    print("  " + datetime.now().strftime("%Y-%m-%d %H:%M"))
    print("=" * 60)

    for result in results:
        check = result["check"]
        ok = result.get("ok", True)
        status = "PASS" if ok else "FAIL"

        print(f"\n{'-' * 60}")
        print(f"  [{status}] {check.upper().replace('_', ' ')}")
        print(f"{'-' * 60}")

        if check == "mojibake":
            print(f"  Files scanned:      {result['total_scanned']}")
            print(f"  Files with issues:  {result['files_with_issues']}")
            print(f"  Total corruptions:  {result['total_hits']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['hits'])} hits)")
                    for hit in issue["hits"][:5]:
                        hit_type = "CP1251" if hit["type"] == "cp1251_symbol" else "DBL-ENC"
                        print(f"      L{hit['line']} [{hit_type}]: '{hit['pattern']}' \u2192 '{hit['replacement']}'")
                    if len(issue["hits"]) > 5:
                        print(f"      ... and {len(issue['hits']) - 5} more")

            if ok:
                print("  No encoding corruption found.")

        elif check == "html_refs":
            print(f"  Total local refs:   {result['total_refs']}")
            print(f"  Dead references:    {result['total_dead']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['dead_refs'])} dead)")
                    for ref in issue["dead_refs"][:5]:
                        print(f"      L{ref['line']}: {ref['ref']}")
                    if len(issue["dead_refs"]) > 5:
                        print(f"      ... and {len(issue['dead_refs']) - 5} more")

            if ok:
                print("  All local references valid.")

        elif check == "encoding":
            print(f"  Files scanned:      {result['total_scanned']}")
            print(f"  Files with issues:  {result['files_with_issues']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    problems = ", ".join(p["type"] for p in issue["problems"])
                    print(f"    {issue['file']}: {problems}")
                    for p in issue["problems"]:
                        print(f"      {p['detail']}")

            if ok:
                print("  All files have clean encoding.")

        elif check == "tag_mismatch":
            print(f"  Files with issues:  {result['files_with_issues']}")
            print(f"  Total problems:     {result['total_problems']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['problems'])} problems)")
                    for p in issue["problems"][:8]:
                        icon = "UNCLOSED" if p["type"] == "unclosed" else "EXTRA </>"
                        print(f"      L{p['line']} [{icon}]: <{p['tag']}>")
                    if len(issue["problems"]) > 8:
                        print(f"      ... and {len(issue['problems']) - 8} more")

            if ok:
                print("  All HTML tags properly matched.")

        elif check == "console":
            print(f"  Files with hits:    {result['files_with_issues']}")
            print(f"  Total hits:         {result['total_hits']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['hits'])} hits)")
                    for hit in issue["hits"][:5]:
                        print(f"      L{hit['line']}: {hit['context']}")
                    if len(issue["hits"]) > 5:
                        print(f"      ... and {len(issue['hits']) - 5} more")

            if not result["issues"]:
                print("  No console.log/debugger found.")

        elif check == "todos":
            print(f"  Total markers:      {result['total']}")
            if result["by_type"]:
                parts = [f"{k}: {v}" for k, v in sorted(result["by_type"].items())]
                print(f"  Breakdown:          {', '.join(parts)}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['hits'])} markers)")
                    for hit in issue["hits"][:3]:
                        print(f"      L{hit['line']} [{hit['marker']}]: {hit['context']}")
                    if len(issue["hits"]) > 3:
                        print(f"      ... and {len(issue['hits']) - 3} more")

            if not result["issues"]:
                print("  No TODO/FIXME/HACK markers found.")

        elif check == "hardcoded":
            print(f"  Files with issues:  {result['files_with_issues']}")
            print(f"  Total hits:         {result['total_hits']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['hits'])} hits)")
                    for hit in issue["hits"][:5]:
                        print(f"      L{hit['line']}: {hit['match']}")
                    if len(issue["hits"]) > 5:
                        print(f"      ... and {len(issue['hits']) - 5} more")

            if ok:
                print("  No hardcoded URLs/tokens found.")

        elif check == "duplicate_ids":
            print(f"  Files with issues:  {result['files_with_issues']}")
            print(f"  Total duplicates:   {result['total_dupes']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['duplicates'])} duplicate IDs)")
                    for d in issue["duplicates"][:5]:
                        print(f"      id=\"{d['id']}\" on lines: {', '.join(str(l) for l in d['lines'])}")
                    if len(issue["duplicates"]) > 5:
                        print(f"      ... and {len(issue['duplicates']) - 5} more")

            if ok:
                print("  No duplicate IDs found.")

        elif check == "file_size":
            print(f"  Files scanned:      {result['total_scanned']}")
            print(f"  Over {FILE_SIZE_THRESHOLD} lines:     {result['files_over_threshold']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    ratio = issue["lines"] / issue["threshold"]
                    severity = "CRITICAL" if ratio > 1.7 else "WARN"
                    print(f"    [{severity}] {issue['file']}: {issue['lines']} lines (threshold {issue['threshold']})")
            else:
                print("  All files within size threshold.")

    # Fix reports
    if fix_reports:
        print("")
        print("=" * 60)
        print("  AUTO-FIX RESULTS")
        print("=" * 60)

        for report in fix_reports:
            check = report["check"]

            if check == "mojibake":
                fixed = report.get("fixed", [])
                total_r = sum(f["replacements"] for f in fixed)
                print(f"\n  Mojibake: {len(fixed)} files, {total_r} replacements")
                for f in fixed:
                    print(f"    {f['file']} ({f['replacements']} replaced)")

            elif check == "encoding":
                fixed = report.get("fixed", [])
                print(f"\n  Encoding: {len(fixed)} files fixed")
                for f in fixed:
                    print(f"    {f['file']}: {', '.join(f['fixes'])}")

    # Summary
    print("")
    print("=" * 60)
    passed = sum(1 for r in results if r.get("ok", True))
    total = len(results)
    overall = "ALL PASS" if passed == total else f"{passed}/{total} PASS"
    print("  SUMMARY: " + overall)
    if fix_reports:
        total_fixes = sum(len(r.get("fixed", [])) for r in fix_reports)
        print(f"  FIXES APPLIED: {total_fixes}")
    print("=" * 60)


# ── Main ────────────────────────────────────────────────────────────

CHECKS = {
    "mojibake": check_mojibake,
    "html_refs": check_html_refs,
    "encoding": check_encoding,
    "tag_mismatch": check_tag_mismatch,
    "console": check_console,
    "todos": check_todos,
    "hardcoded": check_hardcoded,
    "duplicate_ids": check_duplicate_ids,
    "file_size": check_file_size,
}


def main():
    parser = argparse.ArgumentParser(description="Build Lint - pre-build quality checks")
    parser.add_argument(
        "--check",
        choices=list(CHECKS.keys()),
        help="Run a specific check (default: all)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Auto-fix mojibake and encoding issues",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what --fix would do without writing files",
    )
    parser.add_argument(
        "--project",
        type=Path,
        help="Project root directory (default: nearest parent with .git, else the current directory)",
    )
    parser.add_argument(
        "--skip-dir",
        action="append",
        default=[],
        metavar="NAME",
        help="Extra directory name to skip while walking (repeatable)",
    )
    args = parser.parse_args()

    global PROJECT_ROOT
    if args.project:
        if not args.project.is_dir():
            print(f"build-lint: project directory not found: {args.project}", file=sys.stderr)
            sys.exit(2)
        PROJECT_ROOT = args.project.resolve()
    else:
        PROJECT_ROOT = _find_project_root(Path.cwd())
    SKIP_DIRS.update(args.skip_dir)

    if args.dry_run and not args.fix:
        args.fix = True  # --dry-run implies --fix

    # Run checks
    if args.check:
        results = [CHECKS[args.check]()]
    else:
        results = [fn() for fn in CHECKS.values()]

    # Run fixes if requested
    fix_reports = None
    if args.fix:
        fix_reports = run_fixes(results, dry_run=args.dry_run)

    # Output
    if args.json:
        output = {"checks": results}
        if fix_reports:
            output["fixes"] = fix_reports
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        print_text_report(results, fix_reports)

    # Exit code: 0 if all pass, 1 if any fail
    all_ok = all(r.get("ok", True) for r in results)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
