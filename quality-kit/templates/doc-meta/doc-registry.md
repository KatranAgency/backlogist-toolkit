# Document Registry

Purpose: list of every tracked .md and .yaml file in the project, read by doc-health
Audience: maintainers
Status: active
Created: 2026-12-24
Updated: 2026-12-24
Related: doc-standard.md, doc-dependencies.md

doc-health compares this table with the files on disk (check id `registry_sync`).
A file on disk that is missing here fails the check; so does a row whose file is gone.
Paths are relative to the project root and use forward slashes. If you keep the
scaffold under another directory name, change the paths in the first four rows.

Allowed status words: active, draft, archived, duplicate, removed.

| Path | Purpose | Audience | Status |
|------|---------|----------|--------|
| doc-meta/doc-registry.md | Registry of tracked documents | maintainers | active |
| doc-meta/doc-standard.md | Header and status rules for documents | maintainers | active |
| doc-meta/doc-dependencies.md | Which document depends on which | maintainers | active |
| doc-meta/doc-obligations.yaml | Code-to-document freshness rules | maintainers | active |

## Status summary

Rows added by `doc-health --fix` appear above this section under "Auto-added".
