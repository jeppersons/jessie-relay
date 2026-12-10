# Notebook corpus inventory — what the twin can read, and what is missing

Written Dec 9, 2026, with Phase 1 of the notebook_query tool
(see ../NOTEBOOK_TOOL.md and ../notebook.py). This file sits at the
corpus root, outside every topic directory, so the loader never
ingests it as a source document.

## What is loaded now: the Bridge SEED only

`bridge/` holds exactly two files, the only Bridge materials present
in the local tree when Phase 1 was built:

- `bridge-summary-tax-policy-2026-12-06.md` — the Dec 6, 2026 bridge
  summary of the Utah Tax Policy notebook (second refresh).
- `utah-legislative-docket-2026-11-01.md` — the Utah Legislative
  Docket (first edition Nov 1, 2026; last update Dec 9, 2026).

**Say it plainly: this seed is Jessie-compiled summaries plus the
docket — NOT the notebooks' original source documents.** By the
project's own sourcing standard, summaries are never sources. Bridge
answers from this seed rest on summary-level provenance until the
originals are synced, and the docket is a Jessie-compiled digest of
primary sources, not the sources themselves. The full bridge corpus
also still needs the other bridge summaries (Land Use, Nuclear/Data
Futures, Space Futures, AI in Education), which were not in the
local tree — only the Tax Policy one was.

## What the full corpus still needs, per notebook

Every topic directory below exists but is EMPTY (a .gitkeep only).
Until Jessie exports the originals from Google Drive / NotebookLM
and syncs them here, a query against that topic returns the honest
"not loaded on this line yet" result. The originals live in Steve's
Google Drive and in the NotebookLM notebooks themselves; none of
them are in this repository or the local relay tree.

- **AI in Utah Education** (`ai_education/`) — ~121 sources (118
  plus the three AI Summit / Moonshot sources added Dec 9, 2026).
  The largest corpus; nothing local.
- **Utah Land Use** (`land_use/`) — 63 sources. Nothing local.
- **Utah Tax Policy** (`tax_policy/`) — 60 sources. Nothing local
  except the bridge summary of this notebook, which sits in
  `bridge/` and is a summary, not these originals (statutes, adopted
  plans, audits, financial statements).
- **Utah's Nuclear and Data Futures** (`nuclear_data/`) — the
  notebook's original documents (MIDA/Stratos materials and the
  rest). Nothing local.
- **Utah Space Futures** (`space_futures/`) — the notebook's
  original documents. Nothing local.
- **Utah Homelessness** (`homelessness/`) — the Niederhauser
  notebook, 32 sources / 38 items. Nothing local.

## Sync rule (Jessie's duty, from the spec)

When a notebook's sources change, refresh the twin's copy in the
same pass: export the originals to text/markdown, drop them in the
topic's directory under their own real titles, and redeploy. Never
pad a topic directory with Jessie-compiled summaries and call it the
corpus — summaries may ride along only when labeled as themselves,
the way the bridge seed is labeled here.
