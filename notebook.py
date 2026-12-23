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

Registry (Dec 10, 2026, Steve's direction): knowledge/registry.json
is the manifest of notebooks — the Bridge as router/index layer,
each topic notebook its own module. Adding a notebook = corpus
directory + one registry entry + deploy; no code edit, no Bridge
rebuild. topic="all" searches Bridge first, then the topic
shelves, and every passage names its notebook and document.

Current corpus: knowledge/bridge/ holds the Bridge SEED — the Tax
Policy bridge summary (Dec 6, 2026) and the Utah Legislative
Docket — Jessie-compiled summaries plus the docket, NOT the
notebooks' original source documents. Topic shelves hold originals
as they are synced (see registry.json synced counts and
knowledge/INVENTORY.md); an empty shelf returns the honest "not
loaded on this line yet" result.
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
# against the alias sets in knowledge/registry.json (the manifest;
# see topics() below). The dict here is only the fallback when the
# registry file is absent or unreadable. An unmatched topic is an
# honest error result naming the valid topics — never a silent guess
# at a notebook. topic="all" searches every loaded notebook, Bridge
# first.
# ---------------------------------------------------------------------------

_FALLBACK_TOPICS = {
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
    registry = topics()
    if t in registry:
        return t
    best = None
    for key, entry in registry.items():
        for alias in entry["aliases"]:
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


_registry_cache = {}


def topics():
    """{topic_key: entry} from knowledge/registry.json beside the
    corpus, or the hardcoded fallback when the registry is absent
    or unreadable. Entry: label, aliases, role, directory,
    source_count, synced_count, synced, note. Cached per corpus
    root; reset_cache() drops it."""
    root = _corpus_root()
    if root in _registry_cache:
        return _registry_cache[root]
    registry = None
    try:
        with open(os.path.join(root, "registry.json"), encoding="utf-8") as fh:
            raw = json.load(fh)
        registry = {}
        for key, entry in raw.items():
            registry[key] = {
                "label": entry.get("label") or f"the {key} notebook",
                "aliases": tuple(entry.get("aliases") or (key.replace("_", " "),)),
                "role": entry.get("role") or "topic",
                "directory": entry.get("directory") or key,
                "source_count": entry.get("source_count"),
                "synced_count": entry.get("synced_count"),
                "synced": entry.get("synced"),
                "note": entry.get("note") or "",
            }
        if not registry:
            registry = None
    except (OSError, ValueError, AttributeError):
        registry = None
    if registry is None:
        registry = {
            key: {
                "label": label,
                "aliases": aliases,
                "role": "router" if key == "bridge" else "topic",
                "directory": key,
                "source_count": None,
                "synced_count": None,
                "synced": None,
                "note": "",
            }
            for key, (label, aliases) in _FALLBACK_TOPICS.items()
        }
    _registry_cache[root] = registry
    return registry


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
        self._prebuilt = None       # read-only index.db connection
        if not self._load_prebuilt():
            self._load()

    def _load_prebuilt(self):
        """Serve the corpus from a prebuilt knowledge/index.db
        (written by build_index.py when the shelves are refreshed)
        instead of reading and chunking every document in memory.
        The file carries the same FTS5 passages table _build_index
        makes, plus a documents table mirroring self.documents.
        Returns True when the prebuilt index is in use; any problem
        opening or validating it returns False and the caller falls
        back to the in-memory load, unchanged."""
        path = os.path.join(self.root, "index.db")
        if not os.path.isfile(path):
            return False
        con = None
        try:
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            tables = {
                row[0]
                for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE name IN "
                    "('passages', 'documents', 'meta')"
                )
            }
            if tables != {"passages", "documents", "meta"}:
                con.close()
                return False
            documents = {}
            for topic, title in con.execute(
                "SELECT topic, document FROM documents ORDER BY rowid"
            ):
                documents.setdefault(topic, []).append(title)
        except sqlite3.Error:
            if con is not None:
                con.close()
            return False
        self.documents = documents
        self._prebuilt = con
        return True

    def _load(self):
        for topic, entry in topics().items():
            topic_dir = os.path.join(self.root, entry["directory"])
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
        if self._prebuilt is not None:
            match = " OR ".join(f'"{term}"' for term in terms)
            if not match:
                return []
            try:
                rows = self._prebuilt.execute(
                    "SELECT topic, document, body FROM passages "
                    "WHERE topic = ? AND passages MATCH ? "
                    "ORDER BY rank LIMIT ?",
                    (topic, match, limit),
                ).fetchall()
            except sqlite3.Error:
                return []
            return [
                {"topic": t, "document": d, "text": b} for t, d, b in rows
            ]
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

    def bill_chunks(self, topic, code):
        """Chunks in `topic` that carry bill `code` (canonical
        plain form, e.g. "SCR 3") in either spelling — plain
        ("SCR 3", the roster's sponsor-line prefix) or dotted
        ("S.C.R. 3", the roster's heading form) — best first:
        most mentions of the code, then earliest mention, then
        corpus order. Empty when the bill does not appear in
        this topic's documents. Works in both corpus modes:
        the prebuilt index is filtered with FTS phrase matches
        and scored in Python, the in-memory corpus is scanned
        directly (its chunks are already in memory)."""
        parts = code.lower().split()
        plain = parts                       # ["scr", "3"]
        dotted = list(parts[0]) + parts[1:]  # ["s", "c", "r", "3"]
        if self._prebuilt is not None:
            match = " OR ".join(
                '"{}"'.format(" ".join(seq)) for seq in (plain, dotted)
            )
            try:
                rows = self._prebuilt.execute(
                    "SELECT topic, document, body FROM passages "
                    "WHERE topic = ? AND passages MATCH ? LIMIT 50",
                    (topic, match),
                ).fetchall()
            except sqlite3.Error:
                return []
            candidates = [
                {"topic": t, "document": d, "text": b} for t, d, b in rows
            ]
        else:
            candidates = [c for c in self.chunks if c["topic"] == topic]
        scored = []
        for order, chunk in enumerate(candidates):
            tokens = _tokenize(chunk["text"])
            hits = _count_seq(tokens, plain) + _count_seq(tokens, dotted)
            if hits:
                first = min(
                    _first_seq(tokens, plain), _first_seq(tokens, dotted)
                )
                scored.append((-hits, first, order, chunk))
        scored.sort(key=lambda item: item[:3])
        return [chunk for _hits, _first, _order, chunk in scored]


def _tokenize(text):
    return re.findall(r"[a-z0-9][a-z0-9'\-]*", (text or "").lower())


def _query_terms(question):
    return [
        w for w in _tokenize(question) if len(w) >= 3 and w not in _STOPWORDS
    ]


def _count_seq(tokens, seq):
    """Occurrences of `seq` as a contiguous run inside `tokens`."""
    n = len(seq)
    if not n or len(tokens) < n:
        return 0
    return sum(
        1 for i in range(len(tokens) - n + 1) if tokens[i:i + n] == seq
    )


def _first_seq(tokens, seq):
    """Index of the first contiguous run of `seq` in `tokens`,
    or a large sentinel when absent."""
    n = len(seq)
    if n and len(tokens) >= n:
        for i in range(len(tokens) - n + 1):
            if tokens[i:i + n] == seq:
                return i
    return len(tokens) + 1000


# ---------------------------------------------------------------------------
# Bill references (Dec 23, 2026, v2.1 — Steve's live-test finding:
# "she gets confused when you ask for bills by name")
#
# _query_terms keeps only tokens of 3+ characters, so a bill code —
# nothing but short pieces ("S.C.R. 3" -> s/c/r/3, "HB 77" -> hb/77)
# — hands the search almost nothing, and a by-number question ranks
# on whatever subject words happen to be nearby. Spoken forms are
# worse: speech-to-text delivers "ess see are three", "Senate
# Concurrent Resolution 3", "House Bill seventy-seven", and number
# WORDS never match the digits in the roster text.
#
# _detect_bill_refs normalizes every spoken/written form to the
# canonical code ("SCR 3"); query()/_query_all() then pin the
# matching roster entry to the top of the passages via
# _Corpus.bill_chunks. A bare number with no bill type, or a type
# with no number, is NOT a reference; a reference whose bill is not
# in the corpus pins nothing and the normal search runs untouched.
# ---------------------------------------------------------------------------

_BILL_CODES = ("HB", "SB", "HCR", "SCR", "HJR", "SJR", "HR", "SR")

_BILL_PHRASES = (
    (("house", "concurrent", "resolution"), "HCR"),
    (("senate", "concurrent", "resolution"), "SCR"),
    (("house", "joint", "resolution"), "HJR"),
    (("senate", "joint", "resolution"), "SJR"),
    (("house", "bill"), "HB"),
    (("senate", "bill"), "SB"),
    (("house", "resolution"), "HR"),
    (("senate", "resolution"), "SR"),
)

# Speech-to-text letter names for the letters bill codes use.
_LETTER_NAMES = {
    "aitch": "h", "ess": "s", "bee": "b", "see": "c",
    "jay": "j", "are": "r",
}

_NUM_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}

_NUM_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def _number_word_run(tokens, i):
    """Parse a number-word run at tokens[i] ("seventy seven",
    "forty two", "one hundred thirty two"). Returns (value,
    next_index), or (None, i) when tokens[i] starts no number."""
    val = 0
    seen = False
    j = i
    while j < len(tokens):
        tok = tokens[j]
        if tok in _NUM_UNITS:
            val += _NUM_UNITS[tok]
            seen = True
            j += 1
        elif tok in _NUM_TENS:
            val += _NUM_TENS[tok]
            seen = True
            j += 1
        elif tok == "hundred" and seen:
            val = (val or 1) * 100
            j += 1
        elif (
            tok == "and" and seen and j + 1 < len(tokens)
            and (tokens[j + 1] in _NUM_UNITS or tokens[j + 1] in _NUM_TENS)
        ):
            j += 1
        else:
            break
    if seen and val > 0:
        return val, j
    return None, i


def _detect_bill_refs(question):
    """Canonical bill codes ("SCR 3") named in the question, in
    the order spoken, duplicates removed. Recognizes dotted
    ("S.C.R. 3"), undotted ("SCR 3", "HB77"), spelled-out
    ("Senate Concurrent Resolution 3", "House Bill
    seventy-seven"), and speech-to-text letter forms ("ess see
    are three"). A bare number or a bare bill type is not a
    reference."""
    t = (question or "").lower()
    # Collapse dotted abbreviations: "s.c.r." -> "scr", "h.b." -> "hb".
    t = re.sub(r"\b([a-z])\.([a-z])\.([a-z])\.", r"\1\2\3", t)
    t = re.sub(r"\b([a-z])\.([a-z])\.", r"\1\2", t)
    t = re.sub(r"\b([a-z])\.([a-z])\b", r"\1\2", t)
    t = t.replace("-", " ").replace(".", " ")
    raw = re.findall(r"[a-z]+|[0-9]+", t)
    # Item stream: ("num", digits) | ("letter", ch) |
    # ("code", CODE) | ("word", w).
    items = []
    i = 0
    while i < len(raw):
        tok = raw[i]
        if tok.isdigit():
            items.append(("num", tok))
            i += 1
            continue
        val, nxt = _number_word_run(raw, i)
        if val is not None:
            items.append(("num", str(val)))
            i = nxt
            continue
        m = re.fullmatch(r"(hcr|scr|hjr|sjr|hb|sb|hr|sr)([0-9]+)", tok)
        if m:
            items.append(("code", m.group(1).upper()))
            items.append(("num", m.group(2)))
            i += 1
            continue
        if len(tok) > 1 and tok.upper() in _BILL_CODES:
            items.append(("code", tok.upper()))
            i += 1
            continue
        if tok in _LETTER_NAMES:
            items.append(("letter", _LETTER_NAMES[tok]))
            i += 1
            continue
        if len(tok) == 1:
            items.append(("letter", tok))
            i += 1
            continue
        items.append(("word", tok))
        i += 1
    found = []  # (position, "SCR 3")

    def note(pos, code, num):
        found.append((pos, f"{code} {int(num)}"))

    for i, (kind, val) in enumerate(items):
        if kind == "code" and i + 1 < len(items) and items[i + 1][0] == "num":
            note(i, val, items[i + 1][1])
    i = 0
    while i < len(items):
        if items[i][0] != "letter":
            i += 1
            continue
        j = i
        letters = ""
        while j < len(items) and items[j][0] == "letter":
            letters += items[j][1]
            j += 1
        if j < len(items) and items[j][0] == "num":
            for cut in range(len(letters)):
                cand = letters[cut:].upper()
                if cand in _BILL_CODES:
                    note(i, cand, items[j][1])
                    break
        i = j
    for i, (kind, _val) in enumerate(items):
        if kind != "word":
            continue
        for phrase, code in _BILL_PHRASES:
            n = len(phrase)
            window = items[i:i + n]
            if (
                len(window) == n
                and all(k == "word" and v == w for (k, v), w in zip(window, phrase))
                and i + n < len(items)
                and items[i + n][0] == "num"
            ):
                note(i, code, items[i + n][1])
                break
    refs = []
    for _pos, ref in sorted(found):
        if ref not in refs:
            refs.append(ref)
    return refs


def _pinned_hits(corpus, refs, topic_order, per_ref=2):
    """Roster-entry chunks for each detected bill ref, best
    first. Topics are searched in the given order and the search
    stops per ref at the first topic that carries the bill (the
    roster lives on the Bridge shelf). Refs the corpus does not
    carry pin nothing."""
    pinned = []
    for code in refs:
        for key in topic_order:
            if not corpus.loaded(key):
                continue
            found = corpus.bill_chunks(key, code)
            if found:
                pinned.extend(found[:per_ref])
                break
    return pinned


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
    _registry_cache.clear()


def loaded_topics():
    """{topic_key: [document titles]} for whatever is on disk now."""
    corpus = _get_corpus()
    return {topic: list(titles) for topic, titles in corpus.documents.items()}


# ---------------------------------------------------------------------------
# The query
# ---------------------------------------------------------------------------

_HIT_NOTE = (
    "Answer ONLY from these passages, in plain spoken words, and "
    "name the notebook and the document a fact comes from when you "
    "state it (each passage carries both). If the passages do not "
    "actually answer the caller's question, say so honestly — "
    "never fill the gap from memory."
)

_MISS_NOTE = (
    "The notebook documents on this line were searched and do not "
    "cover the caller's question. If a name or term in it may have "
    "been misheard — callers' words reach you through the phone — "
    "make ONE more notebook_query with a sounds-like spelling or "
    "different key words before you conclude. If that also comes "
    "back empty, say plainly that it is not in the record you can "
    "reach, and offer to take a message for Steve — never answer "
    "from memory or guess."
)

_UNLOADED_NOTE = (
    "That notebook's documents are not loaded on this phone line "
    "yet. Say so honestly, and offer to take a message for Steve so "
    "the question can be picked up at the main desk — never invent "
    "what the notebook says."
)


_ALL_ALIASES = {"all", "all notebooks", "every notebook", "all of them"}


def _passages(hits):
    registry = topics()
    return [
        {
            "notebook": registry[hit["topic"]]["label"],
            "document": hit["document"],
            "text": hit["text"][:_PASSAGE_CHARS],
        }
        for hit in hits
    ]


def _query_all(question):
    """Cross-notebook search: Bridge first (what is current, where a
    question belongs), then each loaded topic shelf in registry
    order. Empty shelves are named honestly in the result."""
    registry = topics()
    corpus = _get_corpus()
    terms = _query_terms(question)
    ordered = sorted(
        registry, key=lambda k: 0 if registry[k]["role"] == "router" else 1
    )
    hits = []
    searched, not_loaded = [], []
    for key in ordered:
        if not corpus.loaded(key):
            not_loaded.append(registry[key]["label"])
            continue
        searched.append(registry[key]["label"])
        if terms:
            limit = _PASSAGES_PER_QUERY if registry[key]["role"] == "router" else 2
            hits.extend(corpus.search(key, terms, limit=limit))
    refs = _detect_bill_refs(question)
    if refs:
        pinned = _pinned_hits(corpus, refs, ordered)
        if pinned:
            seen = {(c["topic"], c["document"], c["text"]) for c in pinned}
            hits = pinned + [
                h for h in hits
                if (h["topic"], h["document"], h["text"]) not in seen
            ]
    passages = _passages(hits[:6])
    return {
        "ok": True,
        "topic": "all",
        "topic_label": "all loaded notebooks",
        "corpus_loaded": bool(searched),
        "notebooks_searched": searched,
        "notebooks_not_loaded": not_loaded,
        "passages": passages,
        "note": _HIT_NOTE if passages else _MISS_NOTE,
    }


def query(topic, question):
    """Search one notebook collection, or every loaded notebook
    with topic="all" (Bridge first). Never raises for corpus
    problems: every outcome is a result dict the brain can speak
    around. Passages carry their notebook and document titles."""
    if _norm_topic(topic) in _ALL_ALIASES:
        return _query_all(question)
    key = resolve_topic(topic)
    if key is None:
        valid = ", ".join(sorted(topics())) + ", all"
        return {
            "ok": False,
            "error": "unknown_topic",
            "note": (
                "That is not one of the notebooks on this line. The "
                f"notebooks are: {valid}. Ask the caller which one "
                "they mean, or offer to take a message for Steve."
            ),
        }
    label = topics()[key]["label"]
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
    refs = _detect_bill_refs(question)
    if refs:
        # Bill pinning (Dec 23, 2026, v2.1): a by-number question
        # gets that bill's roster entry first — the requested
        # shelf, then the Bridge-first order the ladder below
        # uses — ahead of whatever the term search made of the
        # short code tokens. No pin when the bill is not carried.
        registry = topics()
        rest = sorted(
            (k for k in registry if k != key),
            key=lambda k: 0 if registry[k]["role"] == "router" else 1,
        )
        pinned = _pinned_hits(corpus, refs, [key] + rest)
        if pinned:
            seen = {(c["topic"], c["document"], c["text"]) for c in pinned}
            hits = pinned + [
                h for h in hits
                if (h["topic"], h["document"], h["text"]) not in seen
            ]
            hits = hits[:6]
    passages = _passages(hits)
    if not passages and terms:
        # Search ladder, code rung (Dec 22, 2026): a topic-scoped
        # miss retries ONCE across every loaded shelf before the
        # question is called not-in-the-record. The caller should
        # never have to know which notebook holds the answer — the
        # passages carry their own notebook labels, so a fact found
        # on another shelf is still cited to its own notebook.
        retry = _query_all(question)
        if retry["passages"]:
            passages = retry["passages"]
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

def _tool_definitions():
    """Tool definition with the notebook list generated from the
    registry, so a newly registered notebook appears here with no
    code edit. Bridge-first routing is stated for the brain."""
    registry = topics()
    shelf = "; ".join(
        f"{key} ({entry['label']})" for key, entry in registry.items()
    )
    keys = ", ".join(list(registry) + ["all"])
    return [
        {
            "name": "notebook_query",
            "description": (
                "Search the source documents of Steve's research "
                "notebooks — the same documents the Mount Olympus "
                "NotebookLM notebooks are built from, synced to "
                "this line — and return the passages that bear on "
                "the caller's question, each tagged with the "
                "notebook and document it came from. Read-only. "
                f"The notebooks are: {shelf}. Routing: start with "
                "the Bridge for what is current, the docket, or "
                "where a question belongs; go to the topic "
                "notebook for depth; use topic 'all' when unsure "
                "or when a question spans notebooks — it searches "
                "the Bridge first, then the topic shelves. If a "
                "search comes back empty, retry once with a "
                "sounds-like spelling or different key words — "
                "callers' words arrive through the phone and names "
                "get misheard (Valar can arrive as 'valor') — "
                "before concluding the question is not in the "
                "record. Answer "
                "ONLY from the returned passages and name the "
                "notebook and document a fact comes from. Some "
                "notebooks may not be loaded on this line yet; if "
                "the result says so, or that the question is not "
                "in the record, say so honestly and offer to take "
                "a message for Steve — never answer notebook "
                "questions from memory."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": (
                            f"Which notebook to search, one of: {keys}. "
                            "Plain names work too ('tax policy', "
                            "'land use'). Pick by what the caller "
                            "is asking about; 'bridge' for current "
                            "or spanning questions, 'all' to search "
                            "every loaded notebook, Bridge first."
                        ),
                    },
                    "question": {
                        "type": "string",
                        "description": (
                            "The caller's question or topic in "
                            "their own words, e.g. 'what do the "
                            "documents say about the Sweetwater "
                            "tax increment'."
                        ),
                    },
                },
                "required": ["topic", "question"],
            },
        },
    ]


TOOL_DEFINITIONS = _tool_definitions()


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
