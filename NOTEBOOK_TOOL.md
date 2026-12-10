# Notebook knowledge tool for the twin — spec (Steve's direction, Dec 9, 2026)

## What Steve asked
Give the phone twin a tool that lets her read the notebooks — the Mount Olympus
NotebookLM notebooks (AI in Utah Education, Land Use, Tax Policy, Nuclear/Data
Futures, Space Futures, Homelessness, and the Legislative Bridge) — as her
knowledge base for caller questions.

## The honest constraint
NotebookLM (consumer) has NO public API for querying a notebook. The twin
cannot call NotebookLM itself. Google's NotebookLM Enterprise API exists via
Google Cloud, but it is paid, org-level, and the notebooks would have to live
inside that enterprise setup — set aside as too heavy for this project.

## How it works instead
The twin reads what the notebooks are built FROM: the same source documents.
- Jessie (main agent) maintains a synced copy of each notebook's source set on
  the relay side, one collection per notebook (the Bridge is the master set).
- New tool in the twin's brain: `notebook_query(topic, question)` — retrieves
  the relevant passages from that collection at call time and answers from
  them, naming the document drawn on when she states a fact.
- Same pattern as the existing site-knowledge tool (mtolympusproject.org +
  dashboard data), pointed at the notebook sources.

## Rules that ride with it
- Read-only. She never edits a notebook or a source.
- Answers come from the documents, never from Jessie's compiled summaries
  alone and never invented (clean-generation rule: the footnotes are the
  project). If the collection doesn't hold it, she says so and offers to take
  a message.
- Docket facts carry their stamp date, same as the dashboard rule.
- Sync duty is Jessie's: when a notebook's sources change, refresh the twin's
  copy in the same pass (like the docket refresh duty).

## Queue position
Behind the outbound-brief fix (Test 11) — a post-trip build, alongside the
second-person opt-in proof (Tests 6/9/15). Add a test to the test plan when
built: caller asks a notebook question; answer must trace to a named source
document.
