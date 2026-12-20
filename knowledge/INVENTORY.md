# Notebook corpus inventory — what the twin can read, and what is missing

Written Dec 9, 2026, with Phase 1 of the notebook_query tool
(see ../NOTEBOOK_TOOL.md and ../notebook.py); updated Dec 10, 2026
for the registry design (Steve's direction). This file sits at the
corpus root, outside every topic directory, so the loader never
ingests it as a source document.

## The registry (Dec 10, 2026)

`registry.json` in this directory is the manifest of notebooks:
the Bridge as router/index layer, each topic notebook its own
module. notebook.py loads topics, aliases, labels, and shelf
directories from it; the tool description is generated from it;
topic="all" searches Bridge first, then the topic shelves, and
every passage cites its notebook and document. Adding a notebook
= corpus directory + one registry entry + deploy — no code edit,
no Bridge rebuild. Each entry carries source_count (documents in
the NotebookLM notebook), synced_count (originals synced here),
and synced (date of last sync, null = empty shelf, answered
honestly as "not loaded yet").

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

Until Jessie exports the originals from Google Drive / NotebookLM
and syncs them here, a query against an empty topic returns the
honest "not loaded on this line yet" result. The originals live in
Steve's Google Drive and in the NotebookLM notebooks themselves.

- **AI in Utah Education** (`ai_education/`) — ~121 sources (118
  plus the three AI Summit / Moonshot sources added Dec 9, 2026).
  PARTIAL as of Dec 10, 2026: 1 original synced —
  `utah-ai-moonshot-nofo-2026.md`, the Utah AI Moonshot Notice of
  Funding Opportunity. The other ~120 await the export pass;
  answers from this shelf cover only what is synced.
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

## STAGED ADDENDUM — Dec 20, 2026 build (draft, not deployed)

- **Mark Twain — The Collected Works** (`twain/`) — NEW shelf,
  synced in this build: registry entry added (71 originals in the
  NotebookLM notebook, c28e6f4c); corpus fetched Dec 20, 2026 —
  70 numbered .md files in `twain/`, 4,071,100 words (Twain's own
  works 3,512,860; the Paine and Howells biographies 558,240).
  registry.json: synced_count 70, synced 2026-12-20. The one
  numbered source without its own file, #46 The Awful German
  Language, has no text edition anywhere (Gutenberg #20595 is
  audio-only); its full text is Appendix D of A Tramp Abroad
  (027) and rides the shelf inside that file.
- **Legislative Bridge** (`bridge/`) — already a shelf (registry:
  8 of 8, synced Dec 20, 2026, role router). This build's Bridge
  REFRESH is staged with it: the docket is the Dec 19, 2026
  edition (220 numbered items), and the AI in Utah Education and
  Nuclear and Data Futures summaries are refreshed to Dec 20,
  2026, superseding the Dec 10/11 ones; no new registry entry.
- **Staleness warning:** the body of this inventory above still
  describes the Dec 9–10, 2026 state (Bridge seed only, topic
  shelves empty). registry.json — the loader's actual manifest —
  shows all six topic shelves synced Dec 10–11, 2026 with the
  counts recorded there. This file needs a full rewrite against
  the registry at assembly time; trust registry.json until then.

## Sync rule (Jessie's duty, from the spec)

When a notebook's sources change, refresh the twin's copy in the
same pass: export the originals to text/markdown, drop them in the
topic's directory under their own real titles, bump synced_count
and synced in registry.json, and redeploy. Never
pad a topic directory with Jessie-compiled summaries and call it the
corpus — summaries may ride along only when labeled as themselves,
the way the bridge seed is labeled here.
