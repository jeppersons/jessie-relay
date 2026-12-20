"""Local tests for the notebook knowledge tool (notebook.py).

Run:  python3 test_notebook.py
No network, no credentials. Proves:
1. The Phase 1 seed corpus loads from knowledge/bridge/: both seed
   documents are present under their own titles, chunked into
   passages, and EVERY passage is tagged with a document title.
2. A query that hits: docket questions return passages tagged with
   the docket's title; a Tax Policy question returns passages
   tagged with the bridge summary's title; the raw search finds
   the Sweetwater passage in the summary's text.
3. A query that misses returns the not-in-the-record result
   (ok, zero passages) instead of raising or inventing.
4. Topic routing: plain names and aliases resolve to the right
   notebook; an unloaded notebook returns the honest not-loaded
   result; an unknown topic is an error result naming the rule.
5. The brain wiring: notebook_query is in the tool definitions and
   brain's dispatcher runs it end to end; bad input comes back as
   a plain error result.
6. A temp corpus via NOTEBOOK_KNOWLEDGE_DIR: .txt files load, and
   a document with no heading is cited by its filename title.
7. The registry: knowledge/registry.json drives topics(); a temp
   corpus with its own registry registers a new notebook with no
   code change; a temp corpus without one falls back gracefully.
8. topic="all": Bridge passages rank before topic-shelf passages,
   every passage carries its notebook label for citation, and
   empty shelves are named honestly as not loaded.

Dec 20, 2026 build: step 4 routes "mark twain" to the new twain
shelf, and step 7's registry set grows to eight entries (the
twain shelf, 70 of 71 originals synced Dec 20, 2026). Steps 1
and 9 still carry their Phase 1 seed-era expectations — see
PUSH-READY.md; they predate the Dec 10-11, 2026 shelf syncs.
"""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notebook  # noqa: E402
import brain as brain_mod  # noqa: E402

DOCKET_TITLE = "Utah Legislative Docket — AI, Education, and Data Centers"
SUMMARY_TITLE = "Bridge Summary — Utah Tax Policy — 2026-12-06 (second refresh)"
MOONSHOT_TITLE = "Utah AI Moonshot Program — Notice of Funding Opportunity (2026)"


def main():
    # 1. seed corpus load + chunk tagging
    loaded = notebook.loaded_topics()
    assert set(loaded) == {"bridge", "ai_education"}, loaded
    assert loaded["bridge"] == [SUMMARY_TITLE, DOCKET_TITLE], loaded["bridge"]
    assert loaded["ai_education"] == [MOONSHOT_TITLE], loaded["ai_education"]
    corpus = notebook._get_corpus()
    assert corpus._fts is not None, "FTS5 expected in this environment"
    assert len(corpus.chunks) > 10, len(corpus.chunks)
    titles = {SUMMARY_TITLE, DOCKET_TITLE, MOONSHOT_TITLE}
    for chunk in corpus.chunks:
        assert chunk["topic"] in ("bridge", "ai_education")
        assert chunk["document"] in titles, chunk["document"]
        assert chunk["text"].strip()
    print(f"1. corpus loads: Bridge seed + Moonshot original, {len(corpus.chunks)} tagged passages OK")

    # 2. queries that hit, tagged with the right document
    result = notebook.query("bridge", "When does the AI Policy Act repeal date change to 2037?")
    assert result["ok"] and result["corpus_loaded"], result
    assert result["passages"], result
    assert all(p["document"] in titles for p in result["passages"])
    assert any(p["document"] == DOCKET_TITLE for p in result["passages"]), result["passages"]
    result = notebook.query("bridge", "What do the documents say about the Sweetwater tax increment?")
    assert result["passages"], result
    assert any(p["document"] == SUMMARY_TITLE for p in result["passages"]), result["passages"]
    hits = corpus.search("bridge", ["sweetwater"])
    assert hits and "Sweetwater" in hits[0]["text"], hits[:1]
    print("2. hitting queries return passages tagged with the source document OK")

    # 3. a query that misses -> not in the record, no invention
    result = notebook.query("bridge", "What is the wobblefruit jambalaya recipe?")
    assert result["ok"] and result["corpus_loaded"], result
    assert result["passages"] == [], result
    assert "do not cover" in result["note"], result["note"]
    print("3. missing query returns the not-in-the-record result OK")

    # 4. topic routing
    cases = {
        "bridge": "bridge",
        "Legislative Bridge": "bridge",
        "tax policy": "tax_policy",
        "TAX": "tax_policy",
        "land use": "land_use",
        "AI in Utah Education": "ai_education",
        "nuclear": "nuclear_data",
        "space futures": "space_futures",
        "homelessness": "homelessness",
        "mark twain": "twain",
        "Twain": "twain",
    }
    for raw, expected in cases.items():
        assert notebook.resolve_topic(raw) == expected, (raw, expected)
    assert notebook.resolve_topic("cooking recipes") is None
    result = notebook.query("land_use", "What land is in the notebook?")
    assert result["ok"] and result["corpus_loaded"] is False, result
    assert result["passages"] == [], result
    result = notebook.query("cooking", "How do I bake bread?")
    assert result["ok"] is False and result["error"] == "unknown_topic", result
    print("4. topic routing: aliases resolve, unloaded and unknown handled OK")

    # 5. brain wiring + executor contract
    names = [t["name"] for t in notebook.TOOL_DEFINITIONS]
    assert names == ["notebook_query"], names
    brain = brain_mod.JessieBrain()
    session = brain.new_session()
    out = json.loads(
        brain._run_tool(
            session,
            "notebook_query",
            {"topic": "bridge", "question": "What is the R277-334 comment deadline?"},
        )
    )
    assert out["ok"] and out["passages"], out
    out = json.loads(notebook.execute_query(session, {"topic": "bridge", "question": "  "}))
    assert out == {"ok": False, "error": "empty_question"}, out
    out = json.loads(notebook.execute_query(session, {"topic": "", "question": "anything"}))
    assert out == {"ok": False, "error": "empty_topic"}, out
    print("5. brain dispatcher runs notebook_query; bad input is a plain error OK")

    # 6. temp corpus: .txt support + filename-derived title
    tmp = tempfile.mkdtemp(prefix="notebook-test-")
    land = os.path.join(tmp, "land_use")
    os.makedirs(land)
    with open(os.path.join(land, "field-notes.txt"), "w", encoding="utf-8") as fh:
        fh.write(
            "The north parcel survey recorded forty acres of benchland "
            "above the old canal, held by the county since 1987.\n\n"
            "A second parcel near the river bottom was surveyed in 1991 "
            "and noted as floodplain in the county record.\n"
        )
    os.environ["NOTEBOOK_KNOWLEDGE_DIR"] = tmp
    notebook.reset_cache()
    try:
        result = notebook.query("land use", "What does the survey say about the benchland parcel?")
        assert result["ok"] and result["corpus_loaded"], result
        assert result["passages"], result
        assert result["passages"][0]["document"] == "field notes", result["passages"]
    finally:
        del os.environ["NOTEBOOK_KNOWLEDGE_DIR"]
        notebook.reset_cache()
    print("6. temp corpus: .txt loads, filename becomes the cited title OK")

    # 7. registry drives topics; new notebook registers with no code change
    registry = notebook.topics()
    assert set(registry) == {
        "bridge", "ai_education", "land_use", "tax_policy",
        "nuclear_data", "space_futures", "homelessness", "twain",
    }, registry.keys()
    assert registry["bridge"]["role"] == "router"
    assert registry["twain"]["source_count"] == 71
    assert registry["twain"]["synced_count"] == 70
    assert registry["twain"]["synced"] == "2026-12-20"
    assert registry["ai_education"]["synced_count"] == 1
    assert registry["land_use"]["synced"] is None
    desc = notebook.TOOL_DEFINITIONS[0]["description"]
    assert "Legislative Bridge" in desc and "all" in desc, desc[:200]
    tmp = tempfile.mkdtemp(prefix="notebook-registry-")
    os.makedirs(os.path.join(tmp, "bridge"))
    os.makedirs(os.path.join(tmp, "water"))
    with open(os.path.join(tmp, "registry.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "bridge": {"label": "the Legislative Bridge notebook",
                       "aliases": ["bridge"], "role": "router"},
            "water": {"label": "the Utah Water notebook",
                      "aliases": ["water"], "role": "topic"},
        }, fh)
    with open(os.path.join(tmp, "bridge", "docket.md"), "w", encoding="utf-8") as fh:
        fh.write("# Test Docket\n\nThe reservoir bill hearing is set for January.\n")
    with open(os.path.join(tmp, "water", "reservoir.md"), "w", encoding="utf-8") as fh:
        fh.write("# Reservoir Study\n\nThe reservoir holds forty thousand acre-feet.\n")
    os.environ["NOTEBOOK_KNOWLEDGE_DIR"] = tmp
    notebook.reset_cache()
    try:
        assert notebook.resolve_topic("water") == "water"
        result = notebook.query("water", "How much does the reservoir hold?")
        assert result["passages"], result
        assert result["passages"][0]["notebook"] == "the Utah Water notebook"
        assert result["passages"][0]["document"] == "Reservoir Study"
        # 8. topic="all": Bridge first, citation fields, honest shelves
        result = notebook.query("all", "What about the reservoir?")
        assert result["ok"] and result["topic"] == "all", result
        assert result["passages"], result
        assert result["passages"][0]["notebook"] == "the Legislative Bridge notebook", result["passages"]
        assert any(p["notebook"] == "the Utah Water notebook" for p in result["passages"])
        assert all(p["notebook"] and p["document"] for p in result["passages"])
        assert result["notebooks_not_loaded"] == [], result
    finally:
        del os.environ["NOTEBOOK_KNOWLEDGE_DIR"]
        notebook.reset_cache()
    print("7. registry registers a new notebook with no code change OK")
    print("8. topic=all: Bridge first, notebook+document citation OK")

    # 9. real corpus: all-search honesty about empty shelves + partial shelf
    result = notebook.query("all", "How much funding does the Moonshot program offer?")
    assert result["ok"] and result["passages"], result
    assert any(p["document"] == MOONSHOT_TITLE for p in result["passages"]), result["passages"]
    assert any("Land Use" in n for n in result["notebooks_not_loaded"]), result
    assert any("Bridge" in n for n in result["notebooks_searched"]), result
    result = notebook.query("ai_education", "how much funding")
    assert any("5,000,000" in p["text"] for p in result["passages"]), result
    assert result["passages"][0]["notebook"] == "the AI in Utah Education notebook"
    result = notebook.query("land_use", "What is in the land use notebook?")
    assert result["corpus_loaded"] is False and result["passages"] == [], result
    print("9. real corpus: all-search names empty shelves; partial shelf cites OK")

    print("ALL NOTEBOOK TESTS PASSED")


if __name__ == "__main__":
    main()
