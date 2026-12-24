#!/usr/bin/env python3
"""
Doc Health Check - automated documentation validation + auto-fix.

Checks (id as reported in the JSON "check" field):
  registry_sync   markdown/yaml files on disk vs the registry table (fails)
  links           broken relative markdown links (fails)
  headers         required header fields in the first 15 lines (fails)
  mojibake        encoding corruption detection (fails)
  language        mixed Cyrillic/Latin text in one file (informational)
  status_report   summary by registry status (informational)
  stale           active documents not touched for 30+ days (informational)

Project root: --project, else the nearest parent of the current directory
that holds a .git entry, else the current directory.

The registry lives in a scaffold directory inside the project (default
"doc-meta", change with --meta-dir): <meta-dir>/doc-registry.md is required;
<meta-dir>/doc-dependencies.md is read only by --fix for headers.
A ready scaffold is in templates/doc-meta/.

Exit code: 0 when every check passes, 1 when any check fails,
2 on bad input (missing project directory or registry).

Usage:
  python doc-health.py                  # run all checks
  python doc-health.py --check registry # run one check
  python doc-health.py --fix            # auto-fix broken links + headers + mojibake
  python doc-health.py --fix --dry-run  # show what would be fixed
  python doc-health.py --json           # output as JSON
  python doc-health.py --project DIR --meta-dir doc-meta --skip-dir examples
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

DEFAULT_META_DIR = "doc-meta"

# Resolved lazily in main(): --project, then .git, then the current directory.
PROJECT_ROOT = Path.cwd()
META_DIR = DEFAULT_META_DIR
REGISTRY_PATH = PROJECT_ROOT / META_DIR / "doc-registry.md"
STANDARD_PATH = PROJECT_ROOT / META_DIR / "doc-standard.md"
DEPENDENCIES_PATH = PROJECT_ROOT / META_DIR / "doc-dependencies.md"


def _find_project_root(start: Path) -> Path:
    """Nearest parent of `start` (inclusive) holding a .git entry, else `start`."""
    start = start.resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return start


def _configure(root: Path, meta_dir: str) -> None:
    """Point every path global at `root` and the scaffold directory `meta_dir`."""
    global PROJECT_ROOT, META_DIR, REGISTRY_PATH, STANDARD_PATH, DEPENDENCIES_PATH
    PROJECT_ROOT = root
    META_DIR = meta_dir
    REGISTRY_PATH = root / meta_dir / "doc-registry.md"
    STANDARD_PATH = root / meta_dir / "doc-standard.md"
    DEPENDENCIES_PATH = root / meta_dir / "doc-dependencies.md"


# Directories to skip when scanning filesystem (extend with --skip-dir)
SKIP_DIRS = {
    "_archive", "node_modules", ".git", "__pycache__", ".venv", "venv",
}

# File extensions to track
TRACKED_EXTENSIONS = {".md", ".yaml"}

# Extra tracked files that live outside the normal scan (empty by default)
JS_REGISTRY_FILES = set()

# Known mojibake patterns: corrupted → correct (using Unicode escapes)
# These are UTF-8 bytes misread as Windows-1251/CP1252
MOJIBAKE_MAP = {
    "\u0432\u2020\u201c": "\u2193",   # в†" → ↓
    "\u0432\u045a\u201c": "\u2713",   # вњ" → ✓
    "\u0432\u0402\u0443": "\u2022",   # вЂу → •  (bullet)
    "\u0432\u045a\u0401": "\u2728",   # вњЁ → ✨
    "\u0432\u2020\u2019": "\u2192",   # в†' → →
    "\u0432\u0402\u201c": "\u2014",   # вЂ" → —  (em dash)
    "\u0432\u0402\u2122": "\u2019",   # вЂ™ → '  (right quote)
}

# File types to scan for mojibake (broader than just .md)
MOJIBAKE_EXTENSIONS = {".md", ".html", ".js", ".yaml", ".yml", ".css"}


# ── Helpers ─────────────────────────────────────────────────────────

def parse_registry(registry_path: Path) -> dict[str, dict]:
    """Parse doc-registry.md tables into {path: {purpose, audience, status}}."""
    entries = {}
    text = registry_path.read_text(encoding="utf-8")

    # Match table rows: | path | purpose | audience | status |
    row_pattern = re.compile(
        r"^\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|$",
        re.MULTILINE,
    )
    for m in row_pattern.finditer(text):
        path_cell = m.group(1).strip()
        purpose = m.group(2).strip()
        audience = m.group(3).strip()
        status = m.group(4).strip()

        # Skip header/separator rows
        if path_cell in ("Path", "---") or path_cell.startswith("--"):
            continue
        if purpose in ("Purpose", "---") or purpose.startswith("--"):
            continue

        entries[path_cell] = {
            "purpose": purpose,
            "audience": audience,
            "status": status,
        }

    return entries


def scan_filesystem(root: Path) -> set[str]:
    """Scan project for .md and .yaml files, return relative paths."""
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):
        # Prune skipped directories
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]

        rel_dir = Path(dirpath).relative_to(root)

        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext not in TRACKED_EXTENSIONS:
                continue

            rel_path = str(rel_dir / fname).replace("\\", "/")
            # Normalize: remove leading "./"
            if rel_path.startswith("./"):
                rel_path = rel_path[2:]

            found.add(rel_path)

    # Also scan _archive/ specifically
    archive_dir = root / "_archive"
    if archive_dir.exists():
        for fname in os.listdir(archive_dir):
            if Path(fname).suffix.lower() in TRACKED_EXTENSIONS:
                found.add(f"_archive/{fname}")

    return found


def parse_dependencies(dep_path: Path) -> dict[str, list[str]]:
    """Parse doc-dependencies.md to get 'Depends on' for each file."""
    deps = {}
    if not dep_path.exists():
        return deps

    text = dep_path.read_text(encoding="utf-8")
    current_file = None

    for line in text.splitlines():
        # Match ### path/to/file.md or ### path/to/file.yaml
        m = re.match(r"^###\s+(.+\.(?:md|yaml|js))\s*(?:\(.*\))?\s*$", line.strip())
        if m:
            current_file = m.group(1).strip()
            continue

        # Match "- Depends on:" line
        if current_file and line.strip().startswith("- Depends on:"):
            dep_text = line.split(":", 1)[1].strip()
            if dep_text and not dep_text.lower().startswith("none"):
                # Parse comma-separated deps, strip parenthetical comments
                raw_deps = [d.strip() for d in dep_text.split(",")]
                clean_deps = []
                for d in raw_deps:
                    # Remove parenthetical like "(format)", "(used as a sample)"
                    d = re.sub(r"\s*\(.*?\)\s*$", "", d).strip()
                    if d:
                        clean_deps.append(d)
                deps[current_file] = clean_deps

    return deps


def build_file_index(root: Path) -> dict[str, list[str]]:
    """Build filename → [relative_path, ...] index for link resolution."""
    index = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]

        for fname in filenames:
            if not any(fname.endswith(ext) for ext in (".md", ".yaml", ".js")):
                continue
            full = Path(dirpath) / fname
            rel = str(full.relative_to(root)).replace("\\", "/")
            if fname not in index:
                index[fname] = []
            if rel not in index[fname]:
                index[fname].append(rel)

    return index


# ── 1. Registry Sync ───────────────────────────────────────────────

def check_registry_sync() -> dict:
    """Compare filesystem with registry. Return mismatches."""
    registry = parse_registry(REGISTRY_PATH)
    filesystem = scan_filesystem(PROJECT_ROOT)

    registry_paths = set(registry.keys())

    # Files on disk but not in registry
    not_in_registry = filesystem - registry_paths - JS_REGISTRY_FILES
    not_in_registry_filtered = set()
    for p in not_in_registry:
        not_in_registry_filtered.add(p)

    # Registry entries with no file on disk
    missing_from_disk = set()
    for path in registry_paths:
        if path in JS_REGISTRY_FILES:
            full = PROJECT_ROOT / path.replace("/", os.sep)
            if not full.exists():
                missing_from_disk.add(path)
            continue

        full = PROJECT_ROOT / path.replace("/", os.sep)
        if not full.exists():
            missing_from_disk.add(path)

    return {
        "check": "registry_sync",
        "not_in_registry": sorted(not_in_registry_filtered),
        "missing_from_disk": sorted(missing_from_disk),
        "registry_count": len(registry_paths),
        "filesystem_count": len(filesystem),
        "ok": len(not_in_registry_filtered) == 0 and len(missing_from_disk) == 0,
    }


# ── 2. Link Checker ───────────────────────────────────────────────

def extract_md_links(filepath: Path) -> list[dict]:
    """Extract markdown links from a file. Returns [{text, target, line}]."""
    try:
        text = filepath.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []
    return _md_links_of_text(text)


def _md_links_of_text(text: str) -> list[dict]:
    """Markdown links of a text (no disk access): [{text, target, line}].

    The body of the former extract_md_links after the read; the link syntax, the skipped protocols and
    the anchor stripping live here only."""
    links = []

    # Match [text](target) and [text]: target
    link_pattern = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")
    for i, line in enumerate(text.splitlines(), 1):
        for m in link_pattern.finditer(line):
            target = m.group(2).strip()
            # Skip external URLs, anchors, and special protocols
            if target.startswith(("http://", "https://", "#", "mailto:", "file://")):
                continue
            # Strip anchor from target
            target_clean = target.split("#")[0]
            if target_clean:
                links.append({
                    "text": m.group(1),
                    "target": target_clean,
                    "line": i,
                })

    return links


def _count_links_of(path: str, text: str) -> int:
    """Number of links check_links adds to total_links for one file (M11: all extracted links,
    broken or not). `path` is the project-relative path, kept for symmetry with _broken_links_of."""
    return len(_md_links_of_text(text))


def _broken_links_of(rel: str, text: str, exists) -> list[dict]:
    """Broken links of one document text. `exists(directory, target) -> bool` decides whether a link
    target exists: `directory` is the project-relative directory of `rel` ("" for the root), `target`
    the link target as written (anchor stripped). The caller owns the resolution (disk lookup)."""
    directory = rel.rpartition("/")[0]
    broken = []
    for link in _md_links_of_text(text):
        target = link["target"]
        if not exists(directory, target):
            broken.append({
                "file": rel,
                "line": link["line"],
                "target": target,
                "text": link["text"][:50],
            })
    return broken


# When set (--files), link and mojibake checks (hence their --fix) see only
# these project-relative .md paths. None = whole tree, as before.
ONLY_FILES = None


def _skip_file(rel: str) -> bool:
    return ONLY_FILES is not None and rel not in ONLY_FILES


def check_links() -> dict:
    """Check all cross-references between docs."""
    broken = []
    total_links = 0

    # Scan all .md files
    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]

        for fname in filenames:
            if not fname.endswith(".md"):
                continue

            filepath = Path(dirpath) / fname
            rel_file = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
            if _skip_file(rel_file):
                continue
            try:
                text = filepath.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue  # unreadable: no links, as extract_md_links returned []
            total_links += _count_links_of(rel_file, text)

            # Resolve relative to the file's directory, on disk
            broken.extend(_broken_links_of(
                rel_file, text,
                lambda _directory, target, parent=filepath.parent: (parent / target).resolve().exists()))

    # Also scan _archive/
    archive_dir = PROJECT_ROOT / "_archive"
    if archive_dir.exists():
        for fname in os.listdir(archive_dir):
            if not fname.endswith(".md"):
                continue
            filepath = archive_dir / fname
            links = extract_md_links(filepath)
            # Don't count archive links as broken — they're archived

    return {
        "check": "links",
        "broken": broken,
        "total_links": total_links,
        "broken_count": len(broken),
        "ok": len(broken) == 0,
    }


def fix_broken_links(broken: list[dict], dry_run: bool = False) -> dict:
    """Fix broken links by searching for target files on disk."""
    file_index = build_file_index(PROJECT_ROOT)
    fixed = []
    unfixable = []

    for link in broken:
        target_basename = Path(link["target"]).name
        candidates = file_index.get(target_basename, [])

        # Filter out _archive/ and hidden-directory candidates
        candidates = [c for c in candidates
                      if not c.startswith("_archive/")
                      and not any(part.startswith(".") for part in c.split("/")[:-1])]

        if len(candidates) == 1:
            # Compute correct relative path from source file's directory
            source_dir = Path(link["file"]).parent
            target_rel = candidates[0]
            # os.path.relpath expects filesystem paths
            new_rel = os.path.relpath(
                str(PROJECT_ROOT / target_rel),
                str(PROJECT_ROOT / source_dir),
            ).replace("\\", "/")

            if not dry_run:
                filepath = PROJECT_ROOT / link["file"].replace("/", os.sep)
                text = filepath.read_text(encoding="utf-8")
                lines = text.splitlines(keepends=True)
                line_idx = link["line"] - 1
                if line_idx < len(lines):
                    old_line = lines[line_idx]
                    new_line = old_line.replace(link["target"], new_rel)
                    if new_line != old_line:
                        lines[line_idx] = new_line
                        filepath.write_text("".join(lines), encoding="utf-8")

            fixed.append({
                "file": link["file"],
                "line": link["line"],
                "old": link["target"],
                "new": new_rel,
            })
        elif len(candidates) > 1:
            unfixable.append({
                "file": link["file"],
                "line": link["line"],
                "target": link["target"],
                "reason": f"ambiguous: {len(candidates)} candidates",
            })
        else:
            unfixable.append({
                "file": link["file"],
                "line": link["line"],
                "target": link["target"],
                "reason": "file not found on disk",
            })

    return {"fixed": fixed, "unfixable": unfixable}


# ── 3. Header Validator ───────────────────────────────────────────

REQUIRED_HEADER_FIELDS = [
    "Purpose",
    "Audience",
    "Status",
    "Created",
    "Updated",
    "Related",
]

# Files exempt from header validation (README.md is always exempt)
HEADER_EXEMPT = {
    "CHANGELOG.md",
    "LICENSE.md",
}


def validate_header(filepath: Path) -> dict:
    """Check if file has required header fields. Returns {field: found}."""
    try:
        text = filepath.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return {f: False for f in REQUIRED_HEADER_FIELDS}
    return _header_fields_of_text(text)


def _header_fields_of_text(text: str) -> dict:
    """{field: found} for the six required header fields in the first 15 lines of a text."""
    # Check first 15 lines for header fields
    header_lines = text.splitlines()[:15]
    header_text = "\n".join(header_lines)

    results = {}
    for field in REQUIRED_HEADER_FIELDS:
        # Field appears as "Purpose:" at start of line
        pattern = re.compile(rf"^{re.escape(field)}\s*:", re.MULTILINE)
        results[field] = bool(pattern.search(header_text))

    return results


def check_headers() -> dict:
    """Validate headers across all active docs."""
    issues = []
    checked = 0

    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]

        for fname in filenames:
            if not fname.endswith(".md"):
                continue

            filepath = Path(dirpath) / fname
            rel_path = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")

            # Skip exempt files
            if rel_path in HEADER_EXEMPT or fname in HEADER_EXEMPT:
                continue

            # Skip README.md files — they have different structure
            if fname == "README.md":
                continue


            checked += 1
            header = validate_header(filepath)
            missing = [f for f, found in header.items() if not found]

            if missing:
                issues.append({
                    "file": rel_path,
                    "missing_fields": missing,
                })

    return {
        "check": "headers",
        "issues": issues,
        "checked": checked,
        "with_issues": len(issues),
        "ok": len(issues) == 0,
    }


def fix_missing_headers(issues: list[dict], dry_run: bool = False) -> dict:
    """Add missing header fields to files using registry and dependency data."""
    registry = parse_registry(REGISTRY_PATH)
    dependencies = parse_dependencies(DEPENDENCIES_PATH)

    fixed = []

    for issue in issues:
        filepath = PROJECT_ROOT / issue["file"].replace("/", os.sep)
        if not filepath.exists():
            continue

        text = filepath.read_text(encoding="utf-8")
        lines = text.splitlines()

        # Get data from registry
        reg_entry = registry.get(issue["file"], {})

        # Get data from dependencies
        dep_list = dependencies.get(issue["file"], [])

        # Get filesystem date
        try:
            mtime = datetime.fromtimestamp(os.path.getmtime(filepath)).strftime("%Y-%m-%d")
        except OSError:
            mtime = datetime.now().strftime("%Y-%m-%d")

        # Map field names to values
        field_values = {
            "Purpose": reg_entry.get("purpose", "TODO"),
            "Audience": reg_entry.get("audience", "TODO"),
            "Status": reg_entry.get("status", "active").lower(),
            "Created": mtime,
            "Updated": mtime,
            "Related": ", ".join(dep_list) if dep_list else "-",
        }

        # Check which fields already exist in first 15 lines
        existing_fields = set()
        for field in REQUIRED_HEADER_FIELDS:
            for line in lines[:15]:
                if line.strip().startswith(f"{field}:"):
                    existing_fields.add(field)
                    break

        # Build list of new field lines
        new_field_lines = []
        for field in issue["missing_fields"]:
            if field not in existing_fields:
                new_field_lines.append(f"{field}: {field_values[field]}")

        if not new_field_lines:
            continue

        # Find the first # heading
        title_idx = -1
        for i, line in enumerate(lines):
            if line.startswith("# "):
                title_idx = i
                break

        if title_idx == -1:
            # No heading — insert at top
            insert_idx = 0
        else:
            # Insert after heading
            insert_idx = title_idx + 1

        # Build insertion block: blank line + fields + blank line
        block = [""] + new_field_lines

        # If next line is not blank and not empty, add trailing blank
        if insert_idx < len(lines) and lines[insert_idx].strip():
            block.append("")

        if not dry_run:
            for j, field_line in enumerate(block):
                lines.insert(insert_idx + j, field_line)
            filepath.write_text("\n".join(lines), encoding="utf-8")

        fixed.append({
            "file": issue["file"],
            "fields_added": len(new_field_lines),
            "fields": new_field_lines,
        })

    return {"fixed": fixed}


# ── 4. Mojibake Detector ──────────────────────────────────────────

def _mojibake_hits(text: str) -> list[dict]:
    """Mojibake patterns found in a text: [{line, pattern, replacement, context}]."""
    file_hits = []
    for i, line in enumerate(text.splitlines(), 1):
        for pattern, replacement in MOJIBAKE_MAP.items():
            if pattern in line:
                file_hits.append({
                    "line": i,
                    "pattern": pattern,
                    "replacement": replacement,
                    "context": line.strip()[:80],
                })
    return file_hits


def check_mojibake() -> dict:
    """Scan files for encoding corruption patterns."""
    issues = []
    total_scanned = 0

    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]

        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext not in MOJIBAKE_EXTENSIONS:
                continue

            filepath = Path(dirpath) / fname
            if ONLY_FILES is not None and _skip_file(
                    str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")):
                continue
            try:
                text = filepath.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue

            total_scanned += 1
            file_hits = _mojibake_hits(text)

            if file_hits:
                rel_path = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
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
    """Replace mojibake patterns with correct Unicode characters."""
    fixed = []

    for issue in issues:
        filepath = PROJECT_ROOT / issue["file"].replace("/", os.sep)
        if not filepath.exists():
            continue

        text = filepath.read_text(encoding="utf-8")
        new_text = text
        replacements = 0

        for hit in issue["hits"]:
            pattern = hit["pattern"]
            replacement = hit["replacement"]
            count = new_text.count(pattern)
            if count > 0:
                new_text = new_text.replace(pattern, replacement)
                replacements += count

        if replacements > 0 and not dry_run:
            filepath.write_text(new_text, encoding="utf-8")

        if replacements > 0:
            fixed.append({
                "file": issue["file"],
                "replacements": replacements,
            })

    return {"fixed": fixed}


# ── 5. Language Consistency ────────────────────────────────────────

_CYR_RE = re.compile(r'[\u0400-\u04ff]')  # Cyrillic range: U+0400-U+04FF
_LAT_RE = re.compile(r'[a-zA-Z]')


def _language_ratio(text: str):  # -> Optional[tuple[int, int]]
    """(cyrillic letters, latin letters) of a text after stripping code, URLs and paths, or None when
    there are fewer than 50 letters in all (too short to judge)."""
    # Strip code blocks and inline code — they legitimately mix languages
    clean = re.sub(r'```[\s\S]*?```', '', text)
    clean = re.sub(r'`[^`]+`', '', clean)
    # Strip URLs and paths
    clean = re.sub(r'https?://\S+', '', clean)
    clean = re.sub(r'[\w./\\-]+\.\w{1,5}', '', clean)

    cyr_count = len(_CYR_RE.findall(clean))
    lat_count = len(_LAT_RE.findall(clean))
    if cyr_count + lat_count < 50:
        return None
    return cyr_count, lat_count


def check_language() -> dict:
    """Check that each doc uses one language consistently (Cyrillic or Latin, no mixing)."""
    issues = []
    checked = 0

    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fname in filenames:
            if not fname.endswith(".md"):
                continue
            filepath = Path(dirpath) / fname
            rel_path = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
            if fname == "README.md":
                continue
            try:
                text = filepath.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue

            checked += 1
            ratio = _language_ratio(text)
            if ratio is None:
                continue  # too short to judge
            cyr_count, lat_count = ratio
            total = cyr_count + lat_count

            cyr_pct = cyr_count / total
            lat_pct = lat_count / total
            # Mixed = both above 30%
            if cyr_pct > 0.30 and lat_pct > 0.30:
                issues.append({
                    "file": rel_path,
                    "cyrillic_pct": round(cyr_pct * 100),
                    "latin_pct": round(lat_pct * 100),
                })

    return {
        "check": "language",
        "issues": issues,
        "checked": checked,
        "mixed_count": len(issues),
        "ok": True,  # informational — project is bilingual by design
    }


# ── 6. Status Report ──────────────────────────────────────────────

def get_file_mtime(filepath: Path):  # -> Optional[str]
    """Get file modification time as ISO date string."""
    try:
        mtime = os.path.getmtime(filepath)
        return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return None


def check_status_report() -> dict:
    """Generate documentation status report."""
    registry = parse_registry(REGISTRY_PATH)

    # Count by status
    status_counts: dict[str, int] = {}
    by_module: dict[str, list] = {}

    for path, info in registry.items():
        status = info["status"]
        # Normalize status
        status_lower = status.lower()
        if "active" in status_lower:
            status_key = "active"
        elif "draft" in status_lower:
            status_key = "draft"
        elif "archiv" in status_lower:
            status_key = "archive"
        elif "duplicate" in status_lower:
            status_key = "duplicate"
        elif "removed" in status_lower or "deleted" in status_lower:
            status_key = "deleted"
        else:
            status_key = "other"

        status_counts[status_key] = status_counts.get(status_key, 0) + 1

        # Group by module (first path component)
        parts = path.split("/")
        module = parts[0] if len(parts) > 1 else "root"
        if module not in by_module:
            by_module[module] = []

        # Get modification time
        full_path = PROJECT_ROOT / path.replace("/", os.sep)
        mtime = get_file_mtime(full_path) if full_path.exists() else None

        by_module[module].append({
            "path": path,
            "status": status_key,
            "last_modified": mtime,
            "exists": full_path.exists(),
        })

    # Find oldest files (active only, by mtime)
    active_files = []
    for path, info in registry.items():
        if "active" not in info["status"].lower():
            continue
        full_path = PROJECT_ROOT / path.replace("/", os.sep)
        if full_path.exists():
            mtime = os.path.getmtime(full_path)
            active_files.append({"path": path, "mtime": mtime})

    active_files.sort(key=lambda x: x["mtime"])
    stale_files = [
        {"path": f["path"], "last_modified": datetime.fromtimestamp(f["mtime"]).strftime("%Y-%m-%d")}
        for f in active_files[:5]
    ]

    return {
        "check": "status_report",
        "total": len(registry),
        "status_counts": status_counts,
        "by_module": {k: len(v) for k, v in by_module.items()},
        "oldest_active": stale_files,
        "ok": True,
    }


# ── Fix Orchestrator ──────────────────────────────────────────────

def fix_registry_sync(not_in_registry: list[str], missing_from_disk: list[str], dry_run: bool = False) -> dict:
    """Auto-fix registry: add unregistered files, remove missing entries."""
    added = []
    removed = []

    registry_text = REGISTRY_PATH.read_text(encoding="utf-8", errors="replace")

    # Add unregistered files
    new_entries = []
    for rel_path in not_in_registry:
        # Read file header for description
        full = PROJECT_ROOT / rel_path.replace("/", os.sep)
        title = "TBD"
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
        except OSError:
            pass

        desc = title if title != "TBD" else rel_path.split("/")[-1]
        audience = "TBD"
        status = "Active"

        if "experiments/" in rel_path:
            status = "Experiment"
        elif "_archive/" in rel_path:
            status = "Archived"
            audience = "--"
        elif "research" in rel_path.lower():
            status = "Reference"

        entry = f"| {rel_path} | {desc} | {audience} | {status} |"
        new_entries.append(entry)
        added.append(rel_path)

    if new_entries and not dry_run:
        # Append to end of registry before "## Status summary"
        insert_marker = "## Status summary"
        section = "\n## Auto-added (doc-health --fix)\n\n| Path | Purpose | Audience | Status |\n|---|---|---|---|\n"
        section += "\n".join(new_entries) + "\n\n"

        if insert_marker in registry_text:
            registry_text = registry_text.replace(insert_marker, section + insert_marker)
        else:
            registry_text += "\n" + section

    # Remove missing entries
    if missing_from_disk and not dry_run:
        lines = registry_text.split("\n")
        filtered = []
        for line in lines:
            skip = False
            for missing in missing_from_disk:
                if f"| {missing} |" in line or f"| {missing}" in line:
                    skip = True
                    removed.append(missing)
                    break
            if not skip:
                filtered.append(line)
        registry_text = "\n".join(filtered)

    if not dry_run and (added or removed):
        REGISTRY_PATH.write_text(registry_text, encoding="utf-8")

    return {"added": added, "removed": removed}


def run_fixes(results: list[dict], dry_run: bool = False) -> list[dict]:
    """Run auto-fix for all fixable issues. Returns list of fix reports."""
    fix_reports = []
    label = "DRY RUN" if dry_run else "FIX"

    for result in results:
        check = result["check"]

        if check == "registry_sync":
            if result.get("not_in_registry") or result.get("missing_from_disk"):
                report = fix_registry_sync(
                    result.get("not_in_registry", []),
                    result.get("missing_from_disk", []),
                    dry_run=dry_run,
                )
                report["check"] = "registry_sync"
                fix_reports.append(report)

        elif check == "links" and result["broken"]:
            report = fix_broken_links(result["broken"], dry_run=dry_run)
            report["check"] = "links"
            fix_reports.append(report)

        elif check == "headers" and result["issues"]:
            report = fix_missing_headers(result["issues"], dry_run=dry_run)
            report["check"] = "headers"
            fix_reports.append(report)

        elif check == "mojibake" and result["issues"]:
            report = fix_mojibake(result["issues"], dry_run=dry_run)
            report["check"] = "mojibake"
            fix_reports.append(report)

    return fix_reports


# ── Output ─────────────────────────────────────────────────────────

def print_text_report(results, fix_reports=None):  # type: (list, list) -> None
    """Print human-readable report."""
    print("=" * 60)
    print("  DOC HEALTH CHECK")
    print("  " + datetime.now().strftime("%Y-%m-%d %H:%M"))
    print("=" * 60)

    for result in results:
        check = result["check"]
        ok = result.get("ok", True)
        status = "PASS" if ok else "FAIL"

        print(f"\n{'-' * 60}")
        print(f"  [{status}] {check.upper().replace('_', ' ')}")
        print(f"{'-' * 60}")

        if check == "registry_sync":
            print(f"  Registry entries: {result['registry_count']}")
            print(f"  Files on disk:    {result['filesystem_count']}")

            if result["not_in_registry"]:
                print(f"\n  Files NOT in registry ({len(result['not_in_registry'])}):")
                for p in result["not_in_registry"]:
                    print(f"    + {p}")

            if result["missing_from_disk"]:
                print(f"\n  Registry entries with NO file ({len(result['missing_from_disk'])}):")
                for p in result["missing_from_disk"]:
                    print(f"    - {p}")

            if ok:
                print("  All files match registry.")

        elif check == "links":
            print(f"  Total cross-references: {result['total_links']}")
            print(f"  Broken:                 {result['broken_count']}")

            if result["broken"]:
                print()
                for b in result["broken"]:
                    print(f"    {b['file']}:{b['line']}")
                    print(f"      -> {b['target']}")

            if ok:
                print("  All links valid.")

        elif check == "headers":
            print(f"  Files checked:     {result['checked']}")
            print(f"  With header issues: {result['with_issues']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    missing = ", ".join(issue["missing_fields"])
                    print(f"    {issue['file']}")
                    print(f"      missing: {missing}")

            if ok:
                print("  All headers compliant.")

        elif check == "mojibake":
            print(f"  Files scanned:      {result['total_scanned']}")
            print(f"  Files with issues:  {result['files_with_issues']}")
            print(f"  Total corruptions:  {result['total_hits']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']} ({len(issue['hits'])} hits)")
                    for hit in issue["hits"][:5]:
                        print(f"      L{hit['line']}: '{hit['pattern']}' -> '{hit['replacement']}'")
                    if len(issue["hits"]) > 5:
                        print(f"      ... and {len(issue['hits']) - 5} more")

            if ok:
                print("  No encoding corruption found.")

        elif check == "language":
            print(f"  Files checked:      {result['checked']}")
            print(f"  Mixed language:     {result['mixed_count']}")

            if result["issues"]:
                print()
                for issue in result["issues"]:
                    print(f"    {issue['file']}: {issue['cyrillic_pct']}% cyr / {issue['latin_pct']}% lat")

            if ok:
                print("  All docs use consistent language.")

        elif check == "status_report":
            print(f"  Total documents: {result['total']}")
            print()
            for status, count in sorted(result["status_counts"].items()):
                bar = "#" * count
                print(f"    {status:12s} {count:3d}  {bar}")

            print(f"\n  By module:")
            for module, count in sorted(result["by_module"].items(), key=lambda x: -x[1]):
                print(f"    {module:20s} {count:3d}")

            if result["oldest_active"]:
                print(f"\n  Oldest active files (candidates for review):")
                for f in result["oldest_active"]:
                    print(f"    {f['last_modified']}  {f['path']}")

        elif check == "stale":
            if result["stale_count"] > 0:
                paths = ", ".join(s["path"].split("/")[-1] for s in result["stale_docs"][:3])
                more = f" +{result['stale_count'] - 3} more" if result["stale_count"] > 3 else ""
                print(f"  WARNING: {result['stale_count']} docs not updated in {result['threshold_days']}+ days ({paths}{more})")
            else:
                print("  All active docs updated recently.")

        else:
            # Generic fallback so future checks don't crash the reporter.
            for it in result.get("issues", []):
                print(f"    {it}")

    # Fix reports
    if fix_reports:
        print("")
        print("=" * 60)
        print("  AUTO-FIX RESULTS")
        print("=" * 60)

        for report in fix_reports:
            check = report["check"]

            if check == "links":
                fixed = report.get("fixed", [])
                unfixable = report.get("unfixable", [])
                print(f"\n  Links: {len(fixed)} fixed, {len(unfixable)} unfixable")
                for f in fixed:
                    print(f"    {f['file']}:{f['line']}")
                    print(f"      {f['old']} -> {f['new']}")
                for u in unfixable:
                    print(f"    SKIP {u['file']}:{u['line']} ({u['reason']})")

            elif check == "headers":
                fixed = report.get("fixed", [])
                print(f"\n  Headers: {len(fixed)} files fixed")
                for f in fixed:
                    print(f"    {f['file']} (+{f['fields_added']} fields)")

            elif check == "mojibake":
                fixed = report.get("fixed", [])
                total_r = sum(f["replacements"] for f in fixed)
                print(f"\n  Mojibake: {len(fixed)} files, {total_r} replacements")
                for f in fixed:
                    print(f"    {f['file']} ({f['replacements']} replaced)")

    # Summary
    print("")
    print("=" * 60)
    passed = sum(1 for r in results if r.get("ok", True))
    total = len(results)
    overall = "ALL PASS" if passed == total else f"{passed}/{total} PASS"
    print("  SUMMARY: " + overall)
    if fix_reports:
        total_fixes = sum(
            len(r.get("fixed", []))
            for r in fix_reports
        )
        print(f"  FIXES APPLIED: {total_fixes}")
    print("=" * 60)


# ── 7. Stale Doc Detection ────────────────────────────────

def check_stale(threshold_days: int = 30) -> dict:
    """Detect stale docs: active files not modified in threshold_days."""
    import time
    registry = parse_registry(REGISTRY_PATH)
    now = time.time()
    stale = []

    for path, info in registry.items():
        if "active" not in info.get("status", "").lower():
            continue
        full_path = PROJECT_ROOT / path.replace("/", os.sep)
        if not full_path.exists():
            continue
        mtime = os.path.getmtime(full_path)
        age_days = int((now - mtime) / 86400)
        if age_days >= threshold_days:
            stale.append({"path": path, "age_days": age_days})

    stale.sort(key=lambda x: -x["age_days"])

    return {
        "check": "stale",
        "threshold_days": threshold_days,
        "stale_count": len(stale),
        "stale_docs": stale[:10],
        "ok": True,  # WARNING only, never blocking
    }


# ── Main ───────────────────────────────────────────────────────────

CHECKS = {
    "registry": check_registry_sync,
    "links": check_links,
    "headers": check_headers,
    "mojibake": check_mojibake,
    "language": check_language,
    "report": check_status_report,
    "stale": check_stale,
}


def main():
    parser = argparse.ArgumentParser(description="Doc Health Check - documentation validation")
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
        help="Auto-fix broken links, missing headers, and mojibake",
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
        "--meta-dir",
        default=DEFAULT_META_DIR,
        metavar="NAME",
        help="Scaffold directory inside the project that holds doc-registry.md (default: %(default)s)",
    )
    parser.add_argument(
        "--skip-dir",
        action="append",
        default=[],
        metavar="NAME",
        help="Extra directory name to skip while walking (repeatable)",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        metavar="PATH",
        help="Limit the links and mojibake checks (and their --fix) to these files",
    )
    args = parser.parse_args()

    if args.project:
        if not args.project.is_dir():
            print(f"doc-health: project directory not found: {args.project}", file=sys.stderr)
            sys.exit(2)
        root = args.project.resolve()
    else:
        root = _find_project_root(Path.cwd())
    _configure(root, args.meta_dir)
    SKIP_DIRS.update(args.skip_dir)

    if args.files is not None:
        global ONLY_FILES
        ONLY_FILES = set()
        for f in args.files:
            fp = Path(f)
            fp = fp if fp.is_absolute() else Path.cwd() / fp
            try:
                ONLY_FILES.add(str(fp.resolve().relative_to(PROJECT_ROOT)).replace("\\", "/"))
            except ValueError:
                pass

    if args.dry_run and not args.fix:
        args.fix = True  # --dry-run implies --fix

    try:
        if args.check:
            results = [CHECKS[args.check]()]
        else:
            results = [fn() for fn in CHECKS.values()]

        fix_reports = None
        if args.fix:
            fix_reports = run_fixes(results, dry_run=args.dry_run)
    except FileNotFoundError as exc:
        print(f"doc-health: cannot read {exc.filename or exc}", file=sys.stderr)
        print(f"doc-health: expected the scaffold at {REGISTRY_PATH} "
              f"(copy templates/doc-meta/ into the project or pass --meta-dir)", file=sys.stderr)
        sys.exit(2)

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


