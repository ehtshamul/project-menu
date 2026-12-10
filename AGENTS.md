# AGENTS.md - project state

## Current milestone

Milestones 0-4 implemented and live-tested through the browser UI. All 2,974 study pages
are OCR'd (154 flagged for review) and the vector index is being rebuilt. Web research is
pending a search key.

## Done

- Environment: Python 3.13, `python -m pip` works, Tesseract 5.4 installed.
- Study material scanned: 2,974 JPGs, 45 folders mapped, topic map confirmed.
- `config/syllabus.json`, `blueprint.json`, `settings.yaml`, `topic_map.json`.
- SQLite schema, Groq client (live model discovery + retries), blueprint maths,
  MCQ generator, randomiser, exam session (timer/autosave/resume/double-submit guard),
  evaluator, analytics with recommendations, four-level dedupe, exports, backup.
- Ingestion: preprocessing, Tesseract OCR with confidence + SHA-256 cache, cleaning,
  chunking, ChromaDB ONNX embeddings, topic-filtered retrieval, flagged-page review,
  topic map editor.
- Verification: independent solve + evidence check; `Verified` only when all checks pass.
- Web research: Tavily/Brave/Serper behind one interface, HTML extraction, source ranking.
- Gradio UI: Mock Test, Previous Examinations, Analytics, Question Bank (+ build),
  Study Material, Settings (export/backup).
- Live browser test: generated a 10-question exam, answered/navigated, submitted,
  reviewed results, history and analytics; resume after reload preserved answers.
- AI assessment: teacher-style simplified explanations for wrong answers (Groq), stored per exam.
- PDF export: full assessment report (answers, key, explanations, teacher notes) from the
  results screen and Previous Examinations.
- Reader-friendly theme for light and dark mode (warm paper/charcoal + teal palette).
- Generation reliability: the Generate click now runs as a background job with progress
  polling by the page timer, so a dropped browser stream can no longer lose the work;
  the exam appears automatically when ready. Exam widgets no longer preserve stale values
  (which had produced phantom saved answers).
- Model-output robustness: explicit section/difficulty in the prompt, per-question
  validation, and coercion of copied placeholders (e.g. "English|Professional");
  one malformed question no longer discards the whole batch.
- Groq output-token guard: `max_tokens` is clamped to `llm.max_output_tokens` (4096) in one
  central place, and generation batches are capped at 4 questions, fixing the HTTP 400
  "max_tokens must be less than or equal to 4096" error on the Streamlit deployment.
- Streamlit Question Bank: one-click "Verify pending questions" batch action.
- Cross-model verification: a second Groq model (auto-selected, e.g. `qwen/qwen3.8-27b`)
  independently solves each question, and `Verified` now requires a cited evidence quote.
  Falls back to the generator model if the verifier is rate-limited.
- Tests: 91 passing (`python -m pytest`).

## How to run

- App: `run_app.bat` (sets `PYTHONPATH=src`)
- Tests: `.venv\Scripts\python.exe -m pytest`
- Ingestion: `$env:PYTHONPATH="src"; .venv\Scripts\python.exe -m fpsc.ingest.pipeline`
- Folder scan: `.venv\Scripts\python.exe -m fpsc.ingest.scanner` with `PYTHONPATH=src`

## How to test

- Automated: `.venv\Scripts\python.exe -m pytest tests/`
- Manual checklist: `docs/TESTING_REPORT.md`
- Scan report: `docs/FOLDER_SCAN_REPORT.md`

## Decisions

See `docs/PLAN.md`. Key ones: ChromaDB ONNX embeddings (transformers blocked by policy),
Python 3.13, practice-default blueprint clearly labelled as unofficial.

## Known constraints

- Application Control policy blocks some DLLs (pip.exe, regex, kernels, mmh3).
- `SEARCH_API_KEY` is not set, so live web research is untested.
- Ingestion of 2,974 pages takes hours; it is cached and resumable.
- The Groq free tier is rate-limited (about 8,000 tokens/minute here), so a large
  verified paper takes a long time to generate; build the bank in batches.

## Next step

Review the 154 flagged OCR pages in the Study Material tab, and test web research once a
search key is added.
