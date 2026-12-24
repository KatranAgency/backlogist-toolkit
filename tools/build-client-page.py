#!/usr/bin/env python3
"""Build one HTML page from a folder of markdown files.

Usage:
    python build-client-page.py --src docs --out page.html --title "Documents"

Order and section titles come from `page-manifest.txt` in the source folder,
one document per line, format `file-name.md | Section title`. Lines starting
with # are ignored. Without a manifest, all .md files are used in alphabetical
order and the file name is the title.

Limitation: this is not full markdown. Supported: headings, lists, tables,
quotes, inline code, links and bold text.
"""
from __future__ import annotations

import argparse
import html
import io
import os
import re
import sys

CSS = """
body{max-width:900px;margin:0 auto;padding:32px 24px;font:16px/1.6 -apple-system,Segoe UI,Roboto,sans-serif;color:#16181d;background:#fbfbfa}
h1.doc{margin:48px 0 8px;padding:10px 14px;background:#16181d;color:#fff;border-radius:6px;font-size:22px}
h1{font-size:22px}h2{margin-top:28px;font-size:19px;border-bottom:1px solid #e3e3e0;padding-bottom:4px}
h3{font-size:17px;margin-top:20px}
table{border-collapse:collapse;width:100%;margin:12px 0;font-size:15px}
th,td{border:1px solid #ddd;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#f0f0ee}
blockquote{border-left:3px solid #c9c9c4;margin:12px 0;padding:2px 14px;color:#555;background:#f5f5f3}
code{background:#eeeeec;padding:1px 5px;border-radius:3px;font-size:14px}
hr{border:0;border-top:1px solid #e3e3e0;margin:24px 0}
a{color:#0b62c4}
li{margin:4px 0}
nav{background:#fff;border:1px solid #e3e3e0;border-radius:8px;padding:14px 18px}
"""


def inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md2html(md: str) -> str:
    out: list[str] = []
    in_ul = in_ol = in_tbl = in_bq = False

    def close() -> None:
        nonlocal in_ul, in_ol, in_tbl, in_bq
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False
        if in_tbl:
            out.append("</table>")
            in_tbl = False
        if in_bq:
            out.append("</blockquote>")
            in_bq = False

    for raw in md.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            close()
            continue
        if line.startswith("#"):
            close()
            lvl = len(line) - len(line.lstrip("#"))
            out.append(f"<h{lvl}>{inline(line[lvl:].strip())}</h{lvl}>")
            continue
        if line.startswith(">"):
            if not in_bq:
                close()
                out.append("<blockquote>")
                in_bq = True
            out.append(f"<p>{inline(line[1:].strip())}</p>")
            continue
        if line.startswith("---") and set(line) <= set("- "):
            close()
            out.append("<hr>")
            continue
        if line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue  # table separator row
            if not in_tbl:
                close()
                out.append("<table>")
                in_tbl = True
                out.append("<tr>" + "".join(f"<th>{inline(c)}</th>" for c in cells) + "</tr>")
                continue
            out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells) + "</tr>")
            continue
        m = re.match(r"^\s*(\d+)\. (.*)$", line)
        if m:
            if not in_ol:
                close()
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{inline(m.group(2))}</li>")
            continue
        m = re.match(r"^\s*[-*] (.*)$", line)
        if m:
            if not in_ul:
                close()
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        if (in_ul or in_ol) and raw.startswith("  "):
            # list item continuation: append to the last <li>
            out[-1] = out[-1][:-5] + " " + inline(line.strip()) + "</li>"
            continue
        close()
        out.append(f"<p>{inline(line)}</p>")
    close()
    return "\n".join(out)


def read_manifest(src: str) -> list[tuple[str, str]]:
    """Return [(title, file name)] from the manifest, or alphabetically."""
    manifest = os.path.join(src, "page-manifest.txt")
    if os.path.exists(manifest):
        items: list[tuple[str, str]] = []
        for line in io.open(manifest, encoding="utf-8").read().split("\n"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" not in line:
                print(f"  SKIPPED manifest line without a separator: {line}", file=sys.stderr)
                continue
            fn, title = (p.strip() for p in line.split("|", 1))
            items.append((title, fn))
        return items
    return [(fn[:-3], fn) for fn in sorted(os.listdir(src)) if fn.endswith(".md")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True, help="folder with markdown documents")
    ap.add_argument("--out", required=True, help="path of the html file to write")
    ap.add_argument("--title", default="Documents", help="page title")
    a = ap.parse_args()

    if not os.path.isdir(a.src):
        print(f"NO SUCH FOLDER: {a.src}", file=sys.stderr)
        return 2

    items = read_manifest(a.src)
    parts, missing = [], []
    for title, fn in items:
        path = os.path.join(a.src, fn)
        if not os.path.exists(path):
            missing.append(fn)
            continue
        body = md2html(io.open(path, encoding="utf-8").read())
        parts.append(f'<section><h1 class="doc">{html.escape(title)}</h1>\n{body}</section>')

    if missing:
        # Loud but non-blocking: a missing document is usually a manifest typo.
        print("FILES FROM THE MANIFEST ARE MISSING: " + ", ".join(missing), file=sys.stderr)
    if not parts:
        print("NOTHING TO BUILD: no document was read", file=sys.stderr)
        return 1

    nav = ("<nav><strong>Contents:</strong><ol>"
           + "".join(f"<li>{html.escape(t)}</li>" for t, fn in items
                     if os.path.exists(os.path.join(a.src, fn)))
           + "</ol></nav>")
    doc = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">\n'
           f"<title>{html.escape(a.title)}</title><style>{CSS}</style></head><body>\n"
           f'<h1 style="margin-top:0">{html.escape(a.title)}</h1>\n{nav}\n' + "".join(parts) +
           "\n</body></html>")

    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    io.open(a.out, "w", encoding="utf-8").write(doc)
    print(f"written: {a.out} ({os.path.getsize(a.out)} bytes, sections: {len(parts)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
