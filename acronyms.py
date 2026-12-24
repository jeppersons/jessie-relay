"""The relay's acronym table — ONE home for every short form the
twin has to hear correctly (twin brain 2026-12-24.8).

Why this exists: the twin works by ear in a world dense with
acronyms, and speech-to-text garbles them ("ess see are" for SCR,
"MITA" — or even "meta" — for MIDA, "EDC" for ECD). Before .8 the
bill-instrument half of this knowledge lived inside notebook.py's
v2.1 bill-reference pinning and the domain half lived nowhere at
all: the model substituted a near-miss instrument (caller asked
SCR 3, she answered S.B. 3) and nothing downstream could tell.

This module is the single table both consumers read:

- notebook.py — LIVE NORMALIZATION: detect_bill_refs (moved here
  unchanged from v2.1) canonicalizes spoken/written bill forms
  before the roster pinning, and domain_terms() adds the canonical
  acronym to the search terms when a caller uses a spoken variant
  or the spelled-out expansion.
- sweep.py — the field-report TRIPWIRE: a caller's normalized
  reference and the twin's answered reference with the SAME number
  but DIFFERENT instruments is a deterministic breakdown signal.

Provenance discipline (Steve's rule, Dec 24, 2026): every entry
below is backed by the twin's own materials — the production v2.1
code, the knowledge shelves, the ECD shelf, or the daily roster —
and the "source" tag on each domain entry says which. Acronyms
Steve named that the materials do NOT back (DABC, the Alcoholic
Beverage Control Commission name) are NOT in this table; they were
reported to him as proposals, not baked in.
"""

import re

# ---------------------------------------------------------------------------
# Legislative instruments (source family: instrument — the v2.1
# production set from notebook.py, Dec 23, 2026). Each code maps to
# its spelled-out phrase; dotted forms ("S.B."), undotted ("SCR 3",
# "HB77"), spelled-out ("Senate Concurrent Resolution 3") and
# speech-to-text letter forms ("ess see are three") all normalize
# to the canonical code via detect_bill_refs below.
# ---------------------------------------------------------------------------

BILL_INSTRUMENTS = {
    "HB": ("house", "bill"),
    "SB": ("senate", "bill"),
    "HCR": ("house", "concurrent", "resolution"),
    "SCR": ("senate", "concurrent", "resolution"),
    "HJR": ("house", "joint", "resolution"),
    "SJR": ("senate", "joint", "resolution"),
    "HR": ("house", "resolution"),
    "SR": ("senate", "resolution"),
}

BILL_CODES = tuple(BILL_INSTRUMENTS)

# Full names, for essences and reports: "SCR" -> "Senate Concurrent
# Resolution".
INSTRUMENT_NAMES = {
    code: " ".join(phrase).title() for code, phrase in BILL_INSTRUMENTS.items()
}

# Phrase matching tries the longest phrases first (v2.1's order), so
# "house concurrent resolution" wins over "house resolution".
_PHRASE_ORDER = ("HCR", "SCR", "HJR", "SJR", "HB", "SB", "HR", "SR")
_BILL_PHRASES = tuple((BILL_INSTRUMENTS[c], c) for c in _PHRASE_ORDER)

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


def detect_bill_refs(question):
    """Canonical bill codes ("SCR 3") named in the text, in the
    order spoken, duplicates removed. Recognizes dotted
    ("S.C.R. 3"), undotted ("SCR 3", "HB77"), spelled-out
    ("Senate Concurrent Resolution 3", "House Bill
    seventy-seven"), and speech-to-text letter forms ("ess see
    are three"). A bare number or a bare bill type is not a
    reference. (Moved unchanged from notebook.py's v2.1 detector,
    Dec 23, 2026.)"""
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
        if len(tok) > 1 and tok.upper() in BILL_CODES:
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
                if cand in BILL_CODES:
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


def parse_bill_ref(ref):
    """"SCR 3" -> ("SCR", 3). Inverse of the canonical form
    detect_bill_refs produces; (None, None) for anything else."""
    m = re.fullmatch(r"([A-Z]+) ([0-9]+)", (ref or "").strip())
    if not m or m.group(1) not in BILL_CODES:
        return None, None
    return m.group(1), int(m.group(2))


# ---------------------------------------------------------------------------
# Domain acronyms — Steve's working vocabulary beyond bill
# instruments. "variants" are spoken/STT forms that should be heard
# as the canonical acronym; a variant's gate, when present, names
# the context that must hold before the mapping applies ("meta"
# means MIDA only in a tax/land context — never in a tech one).
# The spelled-out expansion itself also maps to the canonical form
# (a caller who says "Department of Alcoholic Beverage Services"
# should still find the DABS material).
# ---------------------------------------------------------------------------

DOMAIN_ACRONYMS = {
    # --- Steve's named seeds (Dec 24, 2026) ---
    "MIDA": {
        "expansion": "Military Installation Development Authority",
        "source": "domain-seed",
        "variants": (("mita", None), ("meta", "tax_land")),
    },
    "UIPA": {
        "expansion": "Utah Inland Port Authority",
        "source": "domain-seed",
        "variants": (),
    },
    "USBE": {
        "expansion": "Utah State Board of Education",
        "source": "domain-seed",
        "variants": (),
    },
    # --- Steve's candidates, verified in the materials ---
    "PID": {
        "expansion": "Public Infrastructure District",
        "source": "domain-candidate",
        "variants": (),
    },
    "CCRZ": {
        # The zone is spelled out in the sources (S.B. 272,
        # "Capital City Revitalization Zone"); the acronym form
        # itself is Steve's shorthand.
        "expansion": "Capital City Revitalization Zone",
        "source": "domain-candidate",
        "variants": (),
    },
    "LEA": {
        "expansion": "Local Education Agency",
        "source": "domain-candidate + roster",
        "variants": (),
    },
    # --- Recurring in the knowledge shelves, added in .8 ---
    "EDTIF": {
        "expansion": "Economic Development Tax Increment Financing",
        "source": "ECD shelf",
        "variants": (),
    },
    "GOEO": {
        "expansion": "Governor's Office of Economic Opportunity",
        "source": "ECD shelf",
        # The ECD bridge summary: GOEO is "also referred to as
        # GOED in statute and recent audits."
        "variants": (("goed", None),),
    },
    "UDOT": {
        "expansion": "Utah Department of Transportation",
        "source": "knowledge shelves",
        "variants": (),
    },
    "UTA": {
        "expansion": "Utah Transit Authority",
        "source": "knowledge shelves",
        "variants": (),
    },
    "DEQ": {
        "expansion": "Department of Environmental Quality",
        "source": "knowledge shelves",
        "variants": (("udeq", None),),
    },
    # --- The committee / agency family (ECD shelf, Dec 24, 2026) ---
    "ECD": {
        "expansion": "Economic and Community Development Appropriations Subcommittee",
        "source": "ECD shelf",
        # Steve's own spoken garbles for ECD, named by him on the
        # Dec 24 call: "EDC", "IDC", "ECM".
        "variants": (("edc", None), ("idc", None), ("ecm", None)),
        "phrases": ("economic and community development",),
    },
    "EDWS": {
        "expansion": "Economic Development and Workforce Services Interim Committee",
        "source": "ECD shelf",
        "variants": (),
    },
    "DABS": {
        "expansion": "Department of Alcoholic Beverage Services",
        "source": "ECD shelf",
        "variants": (),
    },
    "DWS": {
        "expansion": "Department of Workforce Services",
        "source": "ECD shelf + roster",
        "variants": (),
    },
    "CCE": {
        "expansion": "Department of Cultural and Community Engagement",
        "source": "ECD shelf",
        "variants": (),
    },
    "EDCUtah": {
        "expansion": "Economic Development Corporation of Utah",
        "source": "ECD shelf",
        "variants": (),
    },
    # --- Roster-mined (daily roster, knowledge/bridge/roster.md) ---
    "PLPCO": {
        "expansion": "Public Lands Policy Coordinating Office",
        "source": "roster",
        "variants": (),
    },
    "SITLA": {
        "expansion": "School and Institutional Trust Lands Administration",
        "source": "roster",
        "variants": (),
    },
    "OPMA": {
        "expansion": "Open and Public Meetings Act",
        "source": "roster",
        "variants": (),
    },
}

# Context gate for gated variants: the mapping applies when the
# search topic is one of these shelves, or the question itself
# carries tax/land words and no tech-context words.
_TAX_LAND_TOPICS = {"tax_policy", "land_use", "nuclear_data", "bridge"}
_TAX_LAND_WORDS = {
    "tax", "taxes", "taxation", "land", "development", "authority",
    "district", "increment", "port", "project", "projects",
    "stratos", "revitalization", "infrastructure", "mida",
}
_TECH_WORDS = {
    "facebook", "instagram", "metaverse", "oculus", "whatsapp",
    "threads", "zuckerberg",
}


def _context_ok(gate, tokens, topic):
    if gate is None:
        return True
    if gate == "tax_land":
        if topic in _TAX_LAND_TOPICS:
            return True
        words = set(tokens)
        return bool(words & _TAX_LAND_WORDS) and not (words & _TECH_WORDS)
    return False


def _contains_seq(tokens, seq):
    n = len(seq)
    if not n or len(tokens) < n:
        return False
    return any(tokens[i:i + n] == seq for i in range(len(tokens) - n + 1))


def domain_terms(question, topic=None):
    """Canonical domain-acronym tokens (lowercase) a question
    should ALSO be searched under, because the caller used the
    canonical form, a spoken/STT variant of it, or its spelled-out
    expansion. Returns each canonical form at most once, in table
    order. This only ever ADDS search terms — it rewrites nothing
    and decides nothing on its own."""
    tokens = re.findall(r"[a-z0-9]+", (question or "").lower())
    if not tokens:
        return []
    found = []
    for canon, entry in DOMAIN_ACRONYMS.items():
        low = canon.lower()
        hit = low in tokens
        if not hit:
            for form, gate in entry["variants"]:
                if form in tokens and _context_ok(gate, tokens, topic):
                    hit = True
                    break
        if not hit:
            phrases = entry.get("phrases") or (entry["expansion"].lower(),)
            for phrase in phrases:
                if _contains_seq(tokens, phrase.split()):
                    hit = True
                    break
        if hit:
            found.append(low)
    return found
