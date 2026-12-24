# Document Standard

Purpose: header and status rules that doc-health enforces
Audience: maintainers
Status: active
Created: 2026-12-24
Updated: 2026-12-24
Related: doc-registry.md

## Required header

Every .md file except README.md and the names listed in HEADER_EXEMPT inside
doc-health.py carries these six fields, one per line as `Field: value`, within the
first 15 lines (check id `headers`):

| Field | Meaning |
|-------|---------|
| Purpose | One sentence: what the document is for |
| Audience | Who reads it |
| Status | One of: active, draft, archived, duplicate, removed |
| Created | Date, YYYY-MM-DD |
| Updated | Date, YYYY-MM-DD |
| Related | Documents it depends on, or `-` |

## Status words

- active: current, kept up to date; counted by the `stale` and `status_report` checks.
- draft: not yet reviewed.
- archived: kept for history, normally under `_archive/`.
- duplicate: superseded by another document.
- removed: deleted from disk, row kept as a record.
