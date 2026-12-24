#!/usr/bin/env python3
"""
doc-obligations -- verify code changes have matching doc updates.

Reads a YAML config that maps code file patterns to required documentation.
Compares modification times: if code is newer than docs, reports warnings.

Product tool: no project-specific knowledge. All mappings come from config.

Usage:
    doc-obligations.py --config obligations.yaml                 # check all
    doc-obligations.py --config obligations.yaml --file path.js  # one file
    doc-obligations.py --config obligations.yaml --recent 24     # last 24h only
    doc-obligations.py --config obligations.yaml --json          # JSON output
    doc-obligations.py --config obligations.yaml --list          # show config
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

SKIP_PARTS = {'.git', 'node_modules', '__pycache__', '_archive'}


# --- Config parser (minimal YAML, no external deps) ---

def parse_config(config_path):
    """Parse obligations config. Supports two doc formats:

    modules:
      name:
        code:
          - "glob/pattern/**"
        docs:
          - "path/to/doc.md"                    # simple string
          - path: "path/to/doc.md"              # structured with audience
            audience: "who reads this doc"
    """
    modules = {}
    current_module = None
    current_key = None
    last_doc = None  # track last doc entry for audience lines

    with open(config_path, 'r', encoding='utf-8') as f:
        for raw_line in f:
            line = raw_line.rstrip('\n\r')
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue

            indent = len(line) - len(line.lstrip())

            if stripped == 'modules:':
                continue
            elif indent == 2 and stripped.endswith(':'):
                current_module = stripped[:-1].strip()
                modules[current_module] = {'code': [], 'docs': []}
                current_key = None
                last_doc = None
            elif indent == 4 and stripped.rstrip(':') in ('code', 'docs'):
                current_key = stripped.rstrip(':')
                last_doc = None
            elif indent >= 6 and stripped.startswith('- '):
                if current_module and current_key:
                    val = stripped[2:].strip().strip('"').strip("'")
                    # Structured doc: "- path: ..."
                    if current_key == 'docs' and val.startswith('path:'):
                        path_val = val[5:].strip().strip('"').strip("'")
                        entry = {'path': path_val, 'audience': ''}
                        modules[current_module]['docs'].append(entry)
                        last_doc = entry
                    else:
                        modules[current_module][current_key].append(val)
                        last_doc = None
            elif indent >= 8 and stripped.startswith('audience:'):
                # audience line after a structured doc entry
                if last_doc is not None:
                    last_doc['audience'] = stripped[9:].strip().strip('"').strip("'")

    return modules


def get_doc_path(doc_entry):
    """Extract path string from a doc entry (string or dict)."""
    if isinstance(doc_entry, dict):
        return doc_entry['path']
    return doc_entry


def get_doc_audience(doc_entry):
    """Extract audience from a doc entry, or empty string."""
    if isinstance(doc_entry, dict):
        return doc_entry.get('audience', '')
    return ''


# --- File matching ---

def find_files(root, patterns):
    """Find files matching glob patterns, skip hidden/archive dirs."""
    root_path = Path(root)
    found = {}
    for pattern in patterns:
        for match in root_path.glob(pattern):
            if not match.is_file():
                continue
            if any(p in SKIP_PARTS for p in match.parts):
                continue
            rel = match.relative_to(root_path).as_posix()
            found[rel] = str(match)
    return found


# --- Obligation check ---

def check_obligations(root, modules, target_file=None, recent_hours=0):
    """Check modules for doc obligation violations.

    Returns list of result dicts per module.
    """
    now = time.time()
    threshold = now - (recent_hours * 3600) if recent_hours > 0 else 0
    results = []

    for name, cfg in modules.items():
        code_files = find_files(root, cfg['code'])

        # If target file specified, skip modules that don't contain it
        if target_file:
            target_norm = target_file.replace('\\', '/')
            if target_norm not in code_files:
                continue

        if not code_files:
            continue

        # If recent_hours set, skip modules with no recently changed code
        if threshold > 0:
            recent = {r: f for r, f in code_files.items()
                      if os.path.getmtime(f) > threshold}
            if not recent:
                continue

        newest_code_mtime = max(os.path.getmtime(f) for f in code_files.values())

        stale_docs = []
        missing_docs = []
        ok_docs = []

        for doc_entry in cfg['docs']:
            doc_rel = get_doc_path(doc_entry)
            audience = get_doc_audience(doc_entry)
            doc_full = os.path.join(root, doc_rel)
            label = f"{doc_rel} [for: {audience}]" if audience else doc_rel
            if not os.path.exists(doc_full):
                missing_docs.append(label)
            elif os.path.getmtime(doc_full) < newest_code_mtime:
                stale_docs.append(label)
            else:
                ok_docs.append(label)

        if missing_docs:
            status = 'fail'
        elif stale_docs:
            status = 'warn'
        else:
            status = 'ok'

        issues = []
        if missing_docs:
            issues.append(f"missing: {', '.join(missing_docs)}")
        if stale_docs:
            issues.append(f"docs older than code: {', '.join(stale_docs)}")

        results.append({
            'module': name,
            'status': status,
            'code_files_count': len(code_files),
            'stale_docs': stale_docs,
            'missing_docs': missing_docs,
            'ok_docs': ok_docs,
            'issues': issues,
        })

    return results


# --- Main ---

def main():
    # Ensure UTF-8 output on Windows
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8')

    p = argparse.ArgumentParser(
        description='Check that code changes are accompanied by doc updates.',
        epilog='Exit codes: 0 = all OK, 1 = warnings/failures found.',
    )
    p.add_argument('--config', required=True,
                   help='Path to obligations YAML config')
    p.add_argument('--project', type=Path,
                   help='Project root (default: nearest parent of the config holding .git, '
                        'else the current directory)')
    p.add_argument('--file',
                   help='Only check the module containing this file (relative path)')
    p.add_argument('--recent', type=int, default=0, metavar='HOURS',
                   help='Only check modules with code modified in last N hours (0=all)')
    p.add_argument('--json', action='store_true', dest='json_out',
                   help='Output as JSON')
    p.add_argument('--list', action='store_true',
                   help='List configured modules and exit')
    args = p.parse_args()

    # Resolve project root
    if args.project:
        root = str(args.project.resolve())
    else:
        root = str(Path.cwd())
        candidate = Path(args.config).resolve().parent
        while True:
            if (candidate / '.git').exists():
                root = str(candidate)
                break
            if candidate == candidate.parent:
                break
            candidate = candidate.parent

    config_path = str(Path(args.config).resolve())
    if not os.path.exists(config_path):
        print(f"Config not found: {config_path}", file=sys.stderr)
        sys.exit(1)

    modules = parse_config(config_path)
    if not modules:
        print("No modules found in config.", file=sys.stderr)
        sys.exit(1)

    if args.list:
        for name, cfg in modules.items():
            print(f"\n[{name}]")
            print(f"  code: {', '.join(cfg['code'])}")
            for doc_entry in cfg['docs']:
                path = get_doc_path(doc_entry)
                audience = get_doc_audience(doc_entry)
                if audience:
                    print(f"  doc: {path}  (audience: {audience})")
                else:
                    print(f"  doc: {path}")
        sys.exit(0)

    results = check_obligations(root, modules,
                                target_file=args.file,
                                recent_hours=args.recent)

    all_ok = all(r['status'] == 'ok' for r in results)

    if args.json_out:
        print(json.dumps({
            'check': 'doc-obligations',
            'ok': all_ok,
            'modules': results,
        }, ensure_ascii=False, indent=2))
    else:
        if not results:
            if not args.file:
                print("No modules with recent code changes.")
        else:
            for r in results:
                if r['status'] == 'ok':
                    continue
                tag = 'FAIL' if r['status'] == 'fail' else 'WARN'
                print(f"[{tag}] {r['module']}: {'; '.join(r['issues'])}")
            if all_ok:
                print("All doc obligations met.")

    sys.exit(0 if all_ok else 1)


if __name__ == '__main__':
    main()
