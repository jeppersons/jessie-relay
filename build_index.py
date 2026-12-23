"""Build knowledge/index.db — the prebuilt search index for
notebook.py (added Dec 22, 2026).

Why: on the phone line, the first knowledge query used to pay the
full cost of loading and chunking every shelf document and building
the FTS index in memory, inside a live call. The index is now built
here, at refresh time, by the same code that serves it: this script
drives notebook.py's own corpus loader over the knowledge directory,
so the shipped index can never drift from the runtime chunking.

The file carries:
- passages: the FTS5 virtual table notebook.py builds in memory
  (same schema, same rowid order = its chunk order), copied out of
  the live in-memory database with SQLite's backup API;
- documents(topic, document): one row per document title, in load
  order — notebook.py reads this instead of scanning the shelves;
- meta(key, value): built_at (UTC ISO), chunk_count, file_count.

notebook.py opens index.db read-only when it is present and falls
back to the in-memory build when it is absent or invalid, so this
file is an accelerator, never a new point of failure.

Usage: python3 build_index.py [knowledge_dir] [--output PATH]
Defaults: knowledge_dir = knowledge (beside this script), output =
<knowledge_dir>/index.db.
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import notebook


def _file_count(root):
    """Source files the corpus loader reads: .md/.txt files with
    content, in the registry's topic directories."""
    count = 0
    for entry in notebook.topics().values():
        topic_dir = os.path.join(root, entry["directory"])
        if not os.path.isdir(topic_dir):
            continue
        for name in sorted(os.listdir(topic_dir)):
            if not name.lower().endswith((".md", ".txt")):
                continue
            try:
                with open(os.path.join(topic_dir, name), encoding="utf-8") as fh:
                    if fh.read().strip():
                        count += 1
            except OSError:
                continue
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "knowledge_dir",
        nargs="?",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge"),
        help="corpus root to index (default: knowledge/ beside this script)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="where to write index.db (default: <knowledge_dir>/index.db)",
    )
    args = parser.parse_args()

    root = os.path.abspath(args.knowledge_dir)
    output = os.path.abspath(args.output) if args.output else os.path.join(root, "index.db")

    # notebook.topics() resolves the registry through _corpus_root(),
    # so point it at the same directory _Corpus is about to load.
    os.environ["NOTEBOOK_KNOWLEDGE_DIR"] = root
    notebook.reset_cache()
    corpus = notebook._Corpus(root)
    if corpus._fts is None:
        print("error: FTS5 unavailable in this sqlite3; cannot build the index", file=sys.stderr)
        return 1

    tmp = output + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    dest = sqlite3.connect(tmp)
    try:
        # The passages table, byte-for-byte the runtime's own build.
        corpus._fts.backup(dest)
        dest.execute("CREATE TABLE documents (topic TEXT, document TEXT)")
        dest.executemany(
            "INSERT INTO documents (topic, document) VALUES (?, ?)",
            [
                (topic, title)
                for topic, titles in corpus.documents.items()
                for title in titles
            ],
        )
        dest.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        dest.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [
                ("built_at", datetime.now(timezone.utc).isoformat()),
                ("chunk_count", str(len(corpus.chunks))),
                ("file_count", str(_file_count(root))),
            ],
        )
        dest.commit()
    finally:
        dest.close()
    os.replace(tmp, output)
    print(
        f"wrote {output}: {len(corpus.chunks)} chunks, "
        f"{sum(len(v) for v in corpus.documents.values())} documents, "
        f"{os.path.getsize(output)} bytes"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
