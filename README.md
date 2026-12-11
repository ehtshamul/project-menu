<div align="center">

# FPSC Library Assistant

**A local-first mock-examination platform for the FPSC Library Assistant test**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#tech-stack)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.68-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)](#tech-stack)
[![pytest](https://img.shields.io/badge/tests-91%20passing-0A9EDC?style=flat-square&logo=pytest&logoColor=white)](#testing)
[![Groq](https://img.shields.io/badge/LLM-Groq-F55036?style=flat-square)](#tech-stack)
[![ChromaDB](https://img.shields.io/badge/Vector%20store-ChromaDB-FF6B35?style=flat-square)](#tech-stack)
[![SQLite](https://img.shields.io/badge/Storage-SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white)](#tech-stack)

*Practice MCQs grounded in your own scanned study pages - generated, independently verified, and assembled into full timed mock exams.*

</div>

---

## Overview

The FPSC Library Assistant test has two parts: **Part I English (20 marks)** and **Part II Professional Test (80 marks)**. This project turns that syllabus into a complete self-hosted practice platform:

1. **Ingest** - OCR your own scanned book pages with confidence scoring, clean and chunk the text, then index embeddings in a local vector store.
2. **Generate** - produce MCQs per syllabus topic, retrieval-grounded in the relevant passages, optionally enriched with web research.
3. **Verify** - independently solve every question with a second model and require a cited evidence quote; reject duplicates at four levels (exact, normalised, token similarity, semantic).
4. **Examine** - assemble 100-question mock exams (20 English + 80 Professional) with a timer, autosave/resume, automatic marking, analytics and PDF assessment reports.

## Features

- **Exact syllabus configuration** - 3 English areas and 13 professional categories, mapped to your own study folders.
- **Configurable mock exams** - question count, difficulty, duration and topic selection, with a clear "unofficial practice" label.
- **Bank-first generation** - only missing questions are generated, validated and shuffled into the paper.
- **Study material ingestion** - Tesseract OCR with confidence, low-quality page flagging, SHA-256 caching and resumable runs; topic-filtered retrieval from ChromaDB.
- **Independent verification** - a second solve plus evidence check; `Verified` only when all checks pass.
- **Four-level duplicate detection** - exact, normalised, token similarity and semantic.
- **Exam engine** - timer, autosave/resume after reload, double-submit guard, previous examinations, question bank.
- **Analytics & recommendations** - per-topic performance tied back to your own study folders.
- **Exports** - PDF assessment report (answers, key, explanations, teacher notes) and one-click database backup.
- **Two interfaces** - Streamlit (primary, deployable) and a Gradio variant for local use.

## How it works

```
Images-by-Topic/            config/syllabus.json
   scanned pages                 syllabus + blueprint
        |                              |
        v                              v
 [ OCR + cleaning ]  -->  [ chunks ] -->  [ ChromaDB embeddings ]
                                                |
                                                v
                             [ topic-filtered retrieval ]
                                                |
                              GROQ LLM  -->  [ MCQ generation ]
                                                |
                                   [ verification: 2nd solve + evidence ]
                                                |
                                   [ 4-level dedupe ] --> [ question bank ]
                                                                |
                                                     [ 100-question mock exam ]
                                                                |
                                        [ marking ] --> [ analytics ] --> [ PDF report ]
```

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.10+ (developed on 3.13) |
| UI | Streamlit 1.68 (primary), Gradio 6 (local variant) |
| LLM | Groq API - model selectable at deploy time (`GROQ_MODEL`) |
| Embeddings | ChromaDB built-in ONNX MiniLM (fully local) |
| Vector store | ChromaDB |
| OCR | Tesseract 5 + pytesseract, OpenCV preprocessing, PyMuPDF |
| Storage | SQLite |
| Data | pandas, NumPy, PyYAML, Pydantic |
| Exports | ReportLab (PDF) |
| Tests | pytest (91 tests) |

## Quick start

Full instructions: [`docs/SETUP.md`](docs/SETUP.md).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# install Tesseract, copy .env.example to .env and add your keys
run_app.bat
```

Or run the Streamlit app directly:

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The app opens locally in your browser (Streamlit's default is `http://localhost:8501`).

## Configuration

Copy `.env.example` to `.env` - it is git-ignored and never committed.

| Variable | Purpose |
| --- | --- |
| `GROQ_API_KEY` | Question generation and verification |
| `GROQ_MODEL` | Optional - pin the Groq model |
| `SEARCH_PROVIDER` / `SEARCH_API_KEY` | Optional web research (Tavily, Brave or Serper) |
| `IMAGES_DIR` | Folder with your scanned pages |
| `TESSERACT_CMD` | Path to `tesseract.exe` |

## Testing

```powershell
.\.venv\Scripts\python.exe -m pytest
```

91 automated tests cover the exam engine, progression/autosave, generation, verifier, assembly, analytics, dedupe/exports, ingestion, research, scanner, schemas and config. The manual checklist and real test results live in [`docs/TESTING_REPORT.md`](docs/TESTING_REPORT.md).

## Project structure

```
app.py                  Streamlit entry point
app_gradio.py           Gradio variant
run_app.bat             Windows launcher (sets PYTHONPATH)
config/                 syllabus, blueprint, topic map, settings
src/fpsc/               exam engine, generation, verification, RAG, OCR ingest,
                        research, analytics, exports, Streamlit + Gradio UI
Images-by-Topic/        scanned study pages used as grounding material
data/                   local caches: OCR text, vector store, exports
docs/                   setup, plan, troubleshooting, testing report, scan inventory
tests/                  pytest suite
```

## Privacy

Book-page excerpts used as context are sent to the Groq API, and search keywords are sent to the search provider. Everything else - OCR, embeddings, vector store, database and results - stays on your machine. `.env` and local databases are git-ignored.

## Honest limits

- These are practice questions, **not official FPSC past papers**.
- "Verified" means supported by retrieved evidence and cross-checked - not guaranteed correct.
- OCR can misread scans; low-confidence pages are flagged for review.
- Local web research requires a search-provider key.

## Documentation

- [`docs/SETUP.md`](docs/SETUP.md) - installation
- [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) - common problems
- [`docs/PLAN.md`](docs/PLAN.md) - architecture decisions
- [`docs/FOLDER_SCAN_REPORT.md`](docs/FOLDER_SCAN_REPORT.md) - study material inventory
- [`docs/TESTING_REPORT.md`](docs/TESTING_REPORT.md) - real test results and open gaps

---

<div align="center">

**Built by [Ehtsham Ul Haq](https://github.com/ehtshamul)** - Librarian | Library Systems & Automation

Python · Streamlit · ChromaDB · Groq · Tesseract OCR · SQLite

[etheshamulhaq.librarian@gmail.com](mailto:etheshamulhaq.librarian@gmail.com)

</div>
