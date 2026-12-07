# Testing report

Real results from this PC, not a template. Date: 2026-12-07.

## Automated tests

`python -m pytest` - **75 passed**.

| Area | Covered by |
|---|---|
| Syllabus structure (20 + 80, 3 English areas, 13 categories, exclusions) | `tests/test_syllabus.py` |
| Blueprint maths (20:80 ratio, near-even spread, rotation, difficulty split) | `tests/test_blueprint.py` |
| SQLite schema, topic sync, question ids | `tests/test_db.py` |
| MCQ schema validation (bad options, duplicates, missing key) | `tests/test_schemas.py` |
| Folder-name topic matching, Groq JSON parsing | `tests/test_scanner_and_llm.py` |
| Option shuffling keeps the key, exam autosave/resume, marking, double submit, timer fields | `tests/test_exam.py` |
| Bank-first assembly, shortage report, reuse window | `tests/test_assembly.py` |
| Verifier downgrade on disagreement/missing evidence/malformed output | `tests/test_verifier.py` |
| Search providers (mocked HTTP), HTML extraction, source ranking | `tests/test_research.py` |
| OCR text cleaning, page-number removal, chunking bounds | `tests/test_ingest_text.py` |
| Four-level duplicate detection, exports, backup restore | `tests/test_dedupe_export.py` |
| Analytics with unattempted topics (regression test) | `tests/test_analytics.py` |
| AI teacher notes and PDF assessment export | `tests/test_ai_review_pdf.py` |
| Study material is never modified (hash + mtime before/after) | `tests/test_readonly.py` |

## Manual/integration checks

- **Folder scan:** 2,976 files, 2,974 JPGs (4.2 GB), 0 unreadable, 0 unsupported;
  45 folders mapped to syllabus topics, 0 unassigned.
- **OCR quality sample:** confidence 93.1, 89.3 and 89.2 on three pages from different books;
  text is readable and topic-relevant.
- **Ingestion pipeline:** 6 pages -> 18 chunks -> 18 vectors in ChromaDB, verified end to end.
- **Full OCR completed:** all 2,974 pages processed, **0 failed**; 2,820 clean and 154 flagged
  for review. Mean confidence 86.5, median 89.8; 120 pages scored below 60. 8,768 chunks
  were built from the extracted text (flagged pages are excluded from the index).
- **Vector index:** 8,556 chunks embedded with the local ONNX model.
- **Topic-filtered retrieval:** queries for Cataloguing (MARC 21), Classification (DDC),
  Basic IT, Vocabulary and Preservation each returned only chunks from folders mapped to
  the requested topic.
- **App smoke test:** Gradio server returned HTTP 200 (68,538 bytes) on 127.0.0.1; all tabs
  (Mock Test, Previous Examinations, Analytics, Question Bank, Study Material, Settings)
  construct successfully.
- **Live Groq check:** 11 models listed, resolved to `openai/gpt-oss-120b`, and a JSON-mode
  completion returned valid JSON.
- **Live RAG + verification check:** retrieved book evidence for the Vocabulary topic,
  generated a question grounded in it, independently verified it, and stored it as
  `Verified` with source `english/Vocabulary/book1/engA-p031.jpg, p. 31`.
- **End-to-end browser test (in-app browser):** generated a 10-question Easy mock exam
  (Complete mode) through the UI in ~12 s; answered 4 questions with navigation; submitted
  through the confirmation step; results showed 0/10, 4 incorrect, 6 unanswered, topic
  breakdown and per-question explanations. The attempt then appeared in Previous
  Examinations and Performance Analytics.
- **Resume after reload:** answered one question, reloaded the page, clicked "Resume
  unfinished test" - the selected answer was restored.
- **Bugs found during live testing and fixed:** number inputs rendered as invalid `0`;
  the model preference list referenced retired models; question topic names came from the
  model instead of the syllabus; unattempted topics showed 0% accuracy and crashed the
  recommendation code (now covered by a regression test).
- **AI assessment (live):** teacher-style notes were generated and stored for all 10
  mistakes of a submitted exam, in simple English, via the results-screen callback.
- **PDF export (live):** a 4-page, 52 KB assessment PDF was produced and parsed back -
  it contains the student's answers, correct answers, explanations and teacher's notes.
- **Theme:** light and dark palettes applied (warm paper + teal in light mode, warm
  charcoal + teal in dark mode) and checked in the in-app browser.
- **Generation reliability fix (verified in the browser):** the Generate click now starts a
  background job and returns immediately; the page timer shows live progress and loads the
  exam automatically when it is ready. A 2-question English exam and a resumed 3-question
  exam were taken end to end, AI teacher notes were generated on screen, and the assessment
  PDF was downloaded from the results screen. Stale exam widgets had produced three phantom
  saved answers in an earlier run; disabling value preservation eliminated it (a fresh run
  saved none).
- **Read-only guarantee:** preprocessing a real scan leaves its SHA-256 hash and mtime unchanged;
  no code path writes inside `Images-by-Topic`.

## Not yet tested - stated honestly

- **Live web research:** no `SEARCH_API_KEY`. Providers are tested against mocked HTTP only.
- **PDF ingestion:** the study folder contains only JPGs, so the PDF text-layer/OCR path has
  not been exercised on real PDFs.

## Known environment constraints

- The Application Control policy blocks some compiled DLLs, so `pip.exe`, `regex`, `kernels`
  and `mmh3` cannot run. The project uses `python -m pip` and ChromaDB's ONNX embeddings.
- Python 3.13 is the only interpreter installed (target range was 3.10-3.12).

## Manual UI checklist

1. `run_app.bat` opens the app at 127.0.0.1:7860.
2. Study Material -> Rescan folder shows page counts.
3. Study Material -> Run OCR with a small batch updates the overview.
4. Flagged pages list loads a page image and its extracted text side by side.
5. Topic map JSON saves without error.
6. Mock Test -> Generate with a populated bank shows a question, timer and navigation.
7. Selecting an answer, navigating away and back keeps the selection (autosave).
8. Refreshing the browser, then "Resume unfinished test", restores the exam.
9. Submit -> confirmation -> result summary, topic breakdown and per-question review.
10. Previous Examinations and Performance Analytics show the submitted attempt.
11. Settings -> Back up now creates a timestamped folder under `data/backups/`.
