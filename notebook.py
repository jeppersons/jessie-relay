"""Notebook knowledge for Jessie's phone brain (Phase 1, Dec 9, 2026).

Steve's direction: the twin should be able to read the Mount Olympus
notebooks — the Legislative Bridge and the topic notebooks behind it
(AI in Utah Education, Land Use, Tax Policy, Nuclear/Data Futures,
Space Futures, Homelessness) — as her knowledge base on a call.

The honest constraint (NOTEBOOK_TOOL.md): consumer NotebookLM has NO
public API, so this tool never talks to NotebookLM. It reads what the
notebooks are built FROM — a synced copy of their source documents,
kept in knowledge/<topic>/ beside this module, one directory per
notebook. Jessie (main desk) refreshes the copy when a notebook's
sources change; the twin only ever reads.

Design, mirroring the site-knowledge tool in tools.py:
- Read-only. There is deliberately NO write path here at all.
- The corpus is loaded lazily, once per process, chunked into
  passages, and every passage is tagged with the title of the
  document it came from, so the twin can name her source when she
  states a fact (the project's standard: the footnotes are the
  project; summaries are never called sources).
- Search is an in-memory SQLite FTS5 index when the runtime's
  sqlite3 has FTS5 (verified in the build environment, sqlite
  3.45.1); otherwise a small in-Python BM25-style scorer over the
  same chunks. Either way the result shape is identical.
- A question the corpus does not cover comes back as an honest
  not-in-the-record result — never an error the call can trip on,
  and never an invitation to answer from the model's memory.
- Corpus root defaults to knowledge/ beside this module and can be
  pointed elsewhere with NOTEBOOK_KNOWLEDGE_DIR (tests use this,
  the same env-override pattern as texting.py's OPTINS_FILE).

Phase 1 seed: knowledge/bridge/ holds ONLY the locally available
Bridge materials — the Tax Policy bridge summary (Dec 6, 2026) and
the Utah Legislative Docket — which are Jessie-compiled summaries
plus the docket, NOT the notebooks' original source documents.
knowledge/INVENTORY.md lists what the full corpus still needs. The
other topic directories are empty for now: a query against them
returns the honest "not loaded on this line yet" result.
"""

import json
import math
import os
import re
import sqlite3
from collections import Counter

# ---------------------------------------------------------------------------
# Topics and routing
#
# The model picks a topic from the caller's question; routing here is
# deterministic: the topic string it sends is normalized and matched
# against the alias sets below. An unmatched topic is an honest error
# result naming the valid topics — never a silent guess at a notebook.
# ---------------------------------------------------------------------------

TOPICS = {
    "bridge": (
        "the Legislative Bridge notebook",
        ("bridge", "legislative bridge", "the bridge", "master notebook"),
    ),
    "ai_education": (
        "the AI in Utah Education notebook",
        (
            "ai education", "ai in education", "ai in utah education",
            "ai in schools", "education", "schools",
        ),
    ),
    "land_use": (
        "the Utah Land Use notebook",
        ("land use", "utah land use", "land"),
    ),
    "tax_policy": (
        "the Utah Tax Policy notebook",
        ("tax policy", "utah tax policy", "tax", "taxes"),
    ),
    "nuclear_data": (
        "the Utah's Nuclear and Data Futures notebook",
        (
            "nuclear data", "nuclear and data", "nuclear data futures",
            "nuclear bet", "utahs nuclear bet", "nuclear", "data futures",
        ),
    ),
    "space_futures": (
        "the Utah Space Futures notebook",
        ("space futures", "utah space futures", "space"),
    ),
    "homelessness": (
        "the Utah Homelessness notebook",
        ("homelessness", "homeless", "niederhauser"),
    ),
}

_PASSAGES_PER_QUERY = 3
_PASSAGE_CHARS = 700
_CHUNK_TARGET_CHARS = 1000
_CHUNK_HARD_CAP = 1200

_STOPWORDS = {
    "the", "and", "for", "what", "when", "where", "which", "who",
    "how", "does", "did", "are", "was", "were", "about", "with",
    "from", "that", "this", "have", "has", "can", "you", "your",
    "will", "would", "there", "their", "them", "then", "than",
    "into", "onto", "over", "under", "much", "many", "some",
}


def _norm_topic(text):
    t = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    return re.sub(r"\s+", " ", t).strip()


def resolve_topic(raw):
    """Map a free-form topic string to a TOPICS key, or None.

    Exact alias match first; then the longest alias that appears in
    (or contains) the normalized string, so 'the tax policy
    notebook' and 'TAX' both land on tax_policy.
    """
    t = _norm_topic(raw)
    if not t:
        return None
    if t in TOPICS:
        return t
    best = None
    for key, (_label, aliases) in TOPICS.items():
        for alias in aliases:
            if t == alias:
                return key
            if alias in t or t in alias:
                if best is None or len(alias) > len(best[1]):
                    best = (key, alias)
    return best[0] if best else None


# ---------------------------------------------------------------------------
# Corpus loading and chunking
# ---------------------------------------------------------------------------

def _corpus_root():
    override = os.environ.get("NOTEBOOK_KNOWLEDGE_DIR", "").strip()
    if override:
        return override
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge")


def _document_title(text, filename):
    """The document's own title: its first markdown H1 when it has
    one, else the filename with separators spaced out. Passages are
    cited by this title, so it must be the document's, never an
    invented label."""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("# "):
            return line[2:].strip()
        if line:
            break
    stem = os.path.splitext(os.path.basename(filename))[0]
    return re.sub(r"\s+", " ", stem.replace("-", " ").replace("_", " ")).strip()


def _clean_paragraph(para):
    """Light markdown flattening so passages read as spoken-source
    text: heading markers, bold, and link syntax reduced to words."""
    t = para.strip()
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = t.replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", t).strip()


def _chunk_document(topic, title, text):
    """Split one document into passages of roughly _CHUNK_TARGET_CHARS,
    merging short paragraphs and hard-splitting oversized ones.
    Every chunk carries the document title it came from."""
    paragraphs = []
    for raw in re.split(r"\n\s*\n", text):
        para = _clean_paragraph(raw)
        if len(para) >= 3 and para.strip("-—* ") != "":
            paragraphs.append(para)
    chunks = []
    current = ""
    for para in paragraphs:
        while len(para) > _CHUNK_HARD_CAP:
            cut = para.rfind(" ", 0, _CHUNK_HARD_CAP)
            if cut < 200:
                cut = _CHUNK_HARD_CAP
            head, para = para[:cut].strip(), para[cut:].strip()
            if current:
                chunks.append(current)
                current = ""
            chunks.append(head)
        if not current:
            current = para
        elif len(current) + 1 + len(para) <= _CHUNK_TARGET_CHARS:
            current = current + " " + para
        else:
            chunks.append(current)
            current = para
    if current:
        chunks.append(current)
    return [
        {"topic": topic, "document": title, "text": chunk} for chunk in chunks
    ]


class _Corpus:
    """All loaded chunks plus the search index over them."""

    def __init__(self, root):
        self.root = root
        self.chunks = []            # [{topic, document, text}]
        self.documents = {}         # topic -> [document titles]
        self._fts = None            # sqlite3 connection, when FTS5 works
        self._idf = {}              # fallback-scorer inverse doc freq
        self._load()

    def _load(self):
        for topic in TOPICS:
            topic_dir = os.path.join(self.root, topic)
            if not os.path.isdir(topic_dir):
                continue
            for name in sorted(os.listdir(topic_dir)):
                if not name.lower().endswith((".md", ".txt")):
                    continue
                path = os.path.join(topic_dir, name)
                try:
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                except OSError:
                    continue
                if not text.strip():
                    continue
                title = _document_title(text, name)
                self.documents.setdefault(topic, []).append(title)
                self.chunks.extend(_chunk_document(topic, title, text))
        self._build_index()

    def _build_index(self):
        try:
            con = sqlite3.connect(":memory:")
            con.execute(
                "CREATE VIRTUAL TABLE passages "
                "USING fts5(topic UNINDEXED, document UNINDEXED, body)"
            )
            con.executemany(
                "INSERT INTO passages (rowid, topic, document, body) "
                "VALUES (?, ?, ?, ?)",
                [
                    (i, c["topic"], c["document"], c["text"])
                    for i, c in enumerate(self.chunks)
                ],
            )
            con.commit()
            self._fts = con
        except sqlite3.Error:
            self._fts = None
            # Fallback: BM25-style idf over chunk token counts.
            df = Counter()
            for chunk in self.chunks:
                for term in set(_tokenize(chunk["text"])):
                    df[term] += 1
            n = max(1, len(self.chunks))
            self._idf = {
                term: math.log(1 + (n - count + 0.5) / (count + 0.5))
                for term, count in df.items()
            }

    def loaded(self, topic):
        return bool(self.documents.get(topic))

    def search(self, topic, terms, limit=_PASSAGES_PER_QUERY):
        """Top passages for one topic, best first. Empty list when
        nothing in that topic matches — the not-in-the-record case."""
        if self._fts is not None:
            match = " OR ".join(f'"{term}"' for term in terms)
            if not match:
                return []
            try:
                rows = self._fts.execute(
                    "SELECT rowid FROM passages "
                    "WHERE topic = ? AND passages MATCH ? "
                    "ORDER BY rank LIMIT ?",
                    (topic, match, limit),
                ).fetchall()
            except sqlite3.Error:
                return []
            return [self.chunks[rowid] for (rowid,) in rows]
        scored = []
        for chunk in self.chunks:
            if chunk["topic"] != topic:
                continue
            counts = Counter(_tokenize(chunk["text"]))
            score = sum(
                counts.get(term, 0) * self._idf.get(term, 0.0)
                for term in set(terms)
            )
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: -item[0])
        return [chunk for _score, chunk in scored[:limit]]


def _tokenize(text):
    return re.findall(r"[a-z0-9][a-z0-9'\-]*", (text or "").lower())


def _query_terms(question):
    return [
        w for w in _tokenize(question) if len(w) >= 3 and w not in _STOPWORDS
    ]


_corpus = None


def _get_corpus():
    global _corpus
    if _corpus is None:
        _corpus = _Corpus(_corpus_root())
    return _corpus


def reset_cache():
    """Drop the loaded corpus so the next query reloads it (tests
    point NOTEBOOK_KNOWLEDGE_DIR at a fresh corpus and call this)."""
    global _corpus
    _corpus = None


def loaded_topics():
    """{topic_key: [document titles]} for whatever is on disk now."""
    corpus = _get_corpus()
    return {topic: list(titles) for topic, titles in corpus.documents.items()}


# ---------------------------------------------------------------------------
# The query
# ---------------------------------------------------------------------------

_HIT_NOTE = (
    "Answer ONLY from these passages, in plain spoken words, and "
    "name the document a fact comes from when you state it. If the "
    "passages do not actually answer the caller's question, say so "
    "honestly — never fill the gap from memory."
)

_MISS_NOTE = (
    "The notebook documents on this line were searched and do not "
    "cover the caller's question. Say plainly that it is not in the "
    "record you can reach, and offer to take a message for Steve — "
    "never answer from memory or guess."
)

_UNLOADED_NOTE = (
    "That notebook's documents are not loaded on this phone line "
    "yet. Say so honestly, and offer to take a message for Steve so "
    "the question can be picked up at the main desk — never invent "
    "what the notebook says."
)


def query(topic, question):
    """Search one notebook collection. Never raises for corpus
    problems: every outcome is a result dict the brain can speak
    around. Passages carry their document titles."""
    key = resolve_topic(topic)
    if key is None:
        valid = ", ".join(sorted(TOPICS))
        return {
            "ok": False,
            "error": "unknown_topic",
            "note": (
                "That is not one of the notebooks on this line. The "
                f"notebooks are: {valid}. Ask the caller which one "
                "they mean, or offer to take a message for Steve."
            ),
        }
    label = TOPICS[key][0]
    corpus = _get_corpus()
    if not corpus.loaded(key):
        return {
            "ok": True,
            "topic": key,
            "topic_label": label,
            "corpus_loaded": False,
            "passages": [],
            "note": _UNLOADED_NOTE,
        }
    terms = _query_terms(question)
    hits = corpus.search(key, terms) if terms else []
    passages = [
        {"document": hit["document"], "text": hit["text"][:_PASSAGE_CHARS]}
        for hit in hits
    ]
    return {
        "ok": True,
        "topic": key,
        "topic_label": label,
        "corpus_loaded": True,
        "passages": passages,
        "note": _HIT_NOTE if passages else _MISS_NOTE,
    }


# ---------------------------------------------------------------------------
# Anthropic tool definition + executor (the module pattern: compare
# texting.TOOL_DEFINITIONS / texting.execute_send)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS = [
    {
        "name": "notebook_query",
        "description": (
            "Search the source documents of one of Steve's research "
            "notebooks — the same documents the Mount Olympus "
            "NotebookLM notebooks are built from, synced to this "
            "line — and return the passages that bear on the "
            "caller's question, each tagged with the document it "
            "came from. Read-only. Use when a caller asks what a "
            "notebook or its documents say about a topic: AI in "
            "Utah education, land use, tax policy, nuclear and data "
            "futures, space futures, homelessness, or the "
            "Legislative Bridge across them. Answer ONLY from the "
            "returned passages and name the document a fact comes "
            "from. If the result says the question is not in the "
            "record, or that the notebook is not loaded on this "
            "line, say so honestly and offer to take a message for "
            "Steve — never answer notebook questions from memory."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": (
                        "Which notebook to search, one of: bridge, "
                        "ai_education, land_use, tax_policy, "
                        "nuclear_data, space_futures, homelessness. "
                        "Plain names work too ('tax policy', 'land "
                        "use'). Pick by what the caller is asking "
                        "about; use bridge for questions that span "
                        "the notebooks or about the docket."
                    ),
                },
                "question": {
                    "type": "string",
                    "description": (
                        "The caller's question or topic in their "
                        "own words, e.g. 'what do the documents say "
                        "about the Sweetwater tax increment'."
                    ),
                },
            },
            "required": ["topic", "question"],
        },
    },
]


def execute_query(session, tool_input):
    """Run one notebook_query call and return a JSON string for the
    tool_result. Never raises (the phonemsg/texting contract): bad
    input and corpus problems come back as plain results the model
    can speak around. The session is accepted for signature parity
    with the other executors; the lookup needs nothing from it —
    the corpus is public project material, not caller data, so no
    opt-in gate applies to reading it."""
    tool_input = tool_input or {}
    try:
        question = str(tool_input.get("question") or "").strip()
        if not question:
            return json.dumps({"ok": False, "error": "empty_question"})
        topic = str(tool_input.get("topic") or "").strip()
        if not topic:
            return json.dumps({"ok": False, "error": "empty_topic"})
        return json.dumps(query(topic, question))
    except Exception as exc:  # noqa: BLE001 - tools must never crash a call
        return json.dumps({"ok": False, "error": f"tool_failed:{exc}"})
