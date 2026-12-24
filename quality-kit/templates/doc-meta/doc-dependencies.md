# Document Dependencies

Purpose: which document depends on which, read by doc-health --fix to fill the Related header field
Audience: maintainers
Status: active
Created: 2026-12-24
Updated: 2026-12-24
Related: doc-registry.md

One block per document: a `###` line with the path, then a `- Depends on:` line with a
comma-separated list, or `none`.

### doc-meta/doc-standard.md
- Depends on: doc-meta/doc-registry.md

### doc-meta/doc-dependencies.md
- Depends on: doc-meta/doc-registry.md
