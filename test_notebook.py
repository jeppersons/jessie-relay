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


def main():
    # 1. seed corpus load + chunk tagging
    loaded = notebook.loaded_topics()
    assert set(loaded) == {"bridge"}, loaded
    assert loaded["bridge"] == [SUMMARY_TITLE, DOCKET_TITLE], loaded["bridge"]
    corpus = notebook._get_corpus()
    assert corpus._fts is not None, "FTS5 expected in this environment"
    assert len(corpus.chunks) > 10, len(corpus.chunks)
    titles = {SUMMARY_TITLE, DOCKET_TITLE}
    for chunk in corpus.chunks:
        assert chunk["topic"] == "bridge"
        assert chunk["document"] in titles, chunk["document"]
        assert chunk["text"].strip()
    print(f"1. seed corpus loads: 2 documents, {len(corpus.chunks)} tagged passages OK")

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

    print("ALL NOTEBOOK TESTS PASSED")


if __name__ == "__main__":
    main()
