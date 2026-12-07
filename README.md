# FPSC Library Assistant

A local mock-examination platform for the FPSC Library Assistant test
(Part I English 20 marks + Part II Professional Test 80 marks).

It generates practice MCQs tailored to the official syllabus structure, grounded in your
own scanned study pages (`Images-by-Topic`) via OCR + retrieval, optionally enriched by
web research, and independently verified before use. It then runs full mock exams with a
timer, autosave/resume, automatic marking and performance analytics.

## Features

- Exact syllabus configuration: 3 English areas and 13 professional categories.
- 100-question mock exams (20 English + 80 Professional), configurable difficulty,
  duration, question count, and topic selection.
- Bank-first generation: only missing questions are generated, then validated and shuffled.
- Study material ingestion: OCR with confidence, low-quality page flagging, caching and
  resumable runs; topic-filtered retrieval from a local vector store.
- Independent verification of every question (second solve + evidence check).
- Duplicate detection at four levels: exact, normalised, token similarity, semantic.
- SQLite storage, exports, one-click backup, previous examinations and analytics with
  study recommendations tied to your own folders.
- Fully local UI on `127.0.0.1` (Gradio), never shared publicly.

## Quick start

See `docs/SETUP.md`. In short:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# install Tesseract, copy .env.example to .env and add your keys
run_app.bat
```

## Privacy

Book-page excerpts used as context are sent to the Groq API, and search keywords are sent
to the search provider. Everything else (OCR, embeddings, vector store, database, results)
stays on this PC.

## Honest limits

- These are practice questions, **not official FPSC past papers**.
- "Verified" means supported by retrieved evidence and cross-checked - not guaranteed correct.
- OCR can misread scans; low-confidence pages are flagged for review.

## Documentation

- `docs/SETUP.md` - installation
- `docs/TROUBLESHOOTING.md` - common problems
- `docs/PLAN.md` - architecture decisions
- `docs/FOLDER_SCAN_REPORT.md` - study material inventory
- `docs/TESTING_REPORT.md` - real test results and what is not yet tested
