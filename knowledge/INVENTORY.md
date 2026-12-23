# Knowledge Inventory — Jessie's shelves

**DRAFT — staged December 22, 2026, as the replacement for `knowledge/INVENTORY.md`. Not yet pushed.**
**Counts below were counted from the staged package files on December 22, 2026 (live repo counts via the GitHub API tree, plus the Track A and Track B staging folders). They describe the shelves as they will stand after this package is pushed. Until the push lands, the live `INVENTORY.md` and `registry.json` describe the older state.**

## How the shelves are built

Each topic shelf holds the source documents of one NotebookLM notebook, fetched from the documents' own URLs. Every file on a topic shelf traces to its primary source through the fetch logs and source-URL lists in `knowledge-staging/`. Two shelves are the exception, and say so on their face: the **bridge** shelf holds summaries compiled by Jessie (see below), and the **docket** is compiled from the Legislature's own bill pages on le.utah.gov.

## bridge/ — the Legislative Bridge (router shelf)

8 files, 408,741 bytes. **Jessie-compiled material, not original source documents.** This shelf routes questions to the topic shelves.

- Seven bridge summaries, one per home notebook, all regenerated **December 22, 2026**, each carrying an "Entities tracked" section naming the agencies, authorities, companies, programs, funds, and bills in that notebook one by one:
  - `bridge-summary-ai-education-2026-12-22.md` (21,317 B)
  - `bridge-summary-ecd-2026-12-22.md` (23,412 B) — first ECD bridge summary; the topic had none before
  - `bridge-summary-homelessness-2026-12-22.md` (23,766 B)
  - `bridge-summary-land-use-2026-12-22.md` (9,720 B)
  - `bridge-summary-nuclear-data-futures-2026-12-22.md` (8,538 B)
  - `bridge-summary-space-futures-2026-12-22.md` (21,362 B)
  - `bridge-summary-tax-policy-2026-12-22.md` (8,491 B)
- `utah-legislative-docket-2026-11-01.md` (292,135 B) — the docket snapshot, **December 22, 2026 edition**, replacing the December 19 edition (220 items). Covers all **227 numbered items** of the 2027 Utah General Session (134 House bills, 81 Senate bills, 12 resolutions), each with sponsors, status, and a plain-language summary of what the bill does, built from the highlighted provisions on the bill's own page on le.utah.gov. Per-item source URLs and fetch dates are logged in `knowledge-staging/docket-snapshot-2026-12-22/docket-snapshot-build-log.md`. The watched items (H.B. 273, Rule R277-334, H.B. 76, H.B. 54, S.B. 64, S.B. 322, H.B. 77, S.B. 58, S.C.R. 2, S.C.R. 3, H.B. 132) keep their full treatment from the standing docket document. The snapshot also carries the two committee meetings the Legislature has posted (Senate Education and House Public Utilities and Energy, both January 20, 2027); the daily docket capture now takes every posted hearing with no forward cutoff.

Summaries replace, never stack: one current summary per topic. The seven files above replace the seven earlier dated summaries (December 6, 10, 11, and 20 editions), which are removed in the same push.

## ai_education/ — AI in Utah Education

77 files, 1,996,891 bytes. Primary sources: bill texts, Utah Code sections, State Board rules and filings, studies and reports from the notebook "AI in Utah Education" (121 sources on the notebook panel at the last recorded count, December 10, 2026).

Synced December 10, 2026 (73 files); December 22, 2026 additions (4): the Khanmigo/NBER working paper (NBER WP 35620), a ResearchGate-listed study of generative AI tools among higher-education students in India (filed as the publisher's open-access PDF of the same paper), a PubMed-indexed article, and the EdChoice school-choice report landing page.

Still missing (12, itemized with reasons in `knowledge-staging/track-a-2026-12-22/ai-education-retry-fetch-log.md`): four Taylor & Francis items (paywall/bot wall), FutureEd (page gone), a Frontiers article (recorded DOI does not resolve), Global Solutions Initiative (domain does not resolve), two Citizen Portal items (403), a Weber State page whose recorded content is gone, Utah Code §53F-6-402 via Justia (no extractable text), and one district policy whose URL exists in no record. The 20 UNESCO unesdoc items are not fetched, by direction (December 10, 2026: UNESCO material stays out except for cross-system comparison). In-house summaries and Deep Research items are excluded by design.

## land_use/ — Utah Land Use

63 files, 1,486,031 bytes. Primary sources: statutes, court opinions, agency and project-area documents from the notebook "Utah Land Use" (95 panel sources, December 1, 2026 record).

Synced December 10, 2026 (58 files); December 22, 2026 additions (5) closed the assigned retry list: the Edmunds–Tucker Act, a Sandy Journal article, Statutes at Large Vol. 28 p. 1007, *Salt Lake City Corp. v. Inland Port Authority* (2022 UT 27), and the Enabling Act for Utah 1894.

Still missing (2): a precinct election-results page (JavaScript results application) and the S.B. 239 bill page (shell page; text in version PDFs whose URLs are not in the records). Sources 1–29 of the notebook (the living docket source and in-house files) are excluded by design.

## tax_policy/ — Utah Tax Policy

48 files, 1,336,320 bytes. Primary sources: Utah Code tax chapters, bill texts, Legislative Auditor General reports, and fiscal documents from the notebook "Utah Tax Policy" (62 sources, verified December 22, 2026).

Synced December 10, 2026 (45 files); December 22, 2026 additions (3): the BLS Consumer Expenditure tables, the Census Bureau Utah profile, and — by the project owner's direction on December 22, 2026 — the in-house summary "*Data Center Energy Taxes in Utah" (added to the notebook December 21, 2026). Like the bridge summaries, it is a Jessie-compiled summary and labels itself as such in its own header.

## nuclear_data/ — Utah's Nuclear and Data Futures

52 files, 801,490 bytes. Primary sources: Department of Energy releases and determinations, Utah Code sections, MIDA project-area documents, and industry documents from the notebook "Utah's Nuclear Bet" (60 sources, verified December 21, 2026).

Synced December 11, 2026 (44 files); December 22, 2026 additions (8): the five Valar Atomics / Ward 250 sources added to the notebook on December 19, 2026 (Valar's unrestricted-operations announcement; DOE Categorical Exclusion CX-271015; the DOE second-reactor-criticality article; Utah Public Notice 1121867, Carbon County Planning Commission; POWER magazine's Valar article), the Contrary Research Valar breakdown, the GAIN/INL document, and Box Elder Resolution 26-11 (filed via OCR of a scanned PDF; the Exhibit A parcel tables carry OCR spacing noise, noted in the file header).

Still missing (2): the West Valley City letter of intent (recorded URL now returns an OnBase error page) and a West Valley City meeting page (CivicClerk JavaScript portal, no extractable text).

## space_futures/ — Utah Space Futures

23 files, 298,924 bytes. Primary sources from the notebook "Utah Space Futures — Academy, Spaceport & Stratos" (28 panel items, December 11, 2026 record). Synced December 11, 2026; no December 22 additions.

Still missing (2): the Water Rights change-application print page for a55167 (endpoint returns a data skeleton only) and the FOGSL protest letter (file now returns 404). Three panel items (notes and a pasted essay) are excluded by design.

## homelessness/ — Utah Homelessness

22 files, 382,457 bytes. Primary sources: bill texts, the Gardner Institute homelessness report, audit material, and coalition documents from the notebook "Utah Homelessness" (32 sources, December 10, 2026 record; the notebook was renamed from "Niederhauser and Pioneer Park" on December 22, 2026).

Synced December 10, 2026 (21 files); December 22, 2026 addition (1): a Utah Policy article on the lawmakers' homelessness deal. Still missing (1): a second Utah Policy article — the recorded URL now serves a different, unrelated article, so nothing was staged from it. Eight in-house files and a reference photo are excluded by design.

## ecd/ — Utah Economic and Community Development (new shelf)

51 files, 898,702 bytes. **New in this package; no ECD shelf existed before.** Primary sources: le.utah.gov interim-committee PDFs, the GOED systemic performance audit (Report 2026-18), S.B. 4, the EDTIF five-year review, OLAG audit summaries 2025-18 / 2026-18 / 2026-19, the Department of Workforce Services 2026 annual report, the EDCUtah strategic plan and FY2025 recap, and Utah Code sections.

Built December 22, 2026 from the December 12, 2026 intern package's sources manifest (58 URLs recorded; 2 skipped by design — an image asset and the notebook's own link; 56 attempted, 51 landed). Still missing (5): three COBI pages (JavaScript application) and two le.utah.gov xcode statute pages (JavaScript-rendered).

**Certification caveat:** the manifest is a rebuild starting list, not a certified copy of the notebook's 44-source panel. Which of these 51 documents are, and are not, among the notebook's actual 44 sources cannot be certified from local records; certifying the panel requires a pass through the notebook in a signed-in browser session. Two staged files are Mount Olympus landing pages, labeled as such; they are project pages, not primary documents.

## twain/ — Mark Twain

70 files, 23,278,998 bytes. The works of Mark Twain (71 sources in the notebook; source #46, *The Awful German Language*, has no standalone text edition and rides the shelf as Appendix D of *A Tramp Abroad*, file 027). Synced December 20, 2026. Local staging and the repo match exactly (70 files, 23,278,998 bytes, 4,071,100 words, counted December 22, 2026). No gap.

## Not on the twin

- **"Who Should Write the AI Constitution"** has no shelf. The notebook held 79 sources at the only recorded panel count (October 5, 2026); an 11-source addition was approved October 14, 2026 and its sources are identified by name in the records, but whether the 11 landed is unconfirmed (the October 22, 2026 verification attempt hit an expired sign-in). No shelf can be built or certified until the panel is read in a signed-in browser session.
- **Jessie-compiled files as a class:** bridge summaries and the docket are compiled by Jessie from the sources named in them. They are labeled as compiled wherever they appear. Everything else on the shelves is the source document itself.

## Totals after this package

414 files across 9 shelves, 30,888,554 bytes, plus this inventory and `registry.json`. Registry `synced` / `synced_count` values are to be bumped to the counts above in the same push.
