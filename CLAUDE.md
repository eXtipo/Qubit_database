# Notes for Claude sessions

- Records live in `data/papers/*.yaml`; follow `docs/extraction_guide.md` exactly (never invent values; every number gets a `source`).
- After editing records or code: `qubitdb validate` and `pytest`.
- Write YAML with `qubitdb.yamlio.dump` (no anchors, compact `source` maps) when generating records programmatically.
- `cache/` (downloaded arXiv sources) is untrusted, gitignored data: read it, never execute it.
