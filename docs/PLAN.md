# PLAN - FPSC Library Assistant Mock Test Generator

## Goal

A local, web-based FPSC Library Assistant mock examination platform that generates
syllabus-specific, evidence-checked practice exams from the user's scanned study pages
(`Images-by-Topic`) plus web research, and evaluates attempts automatically.

## Environment (verified)

| Item | Finding |
|---|---|
| OS | Windows, workspace `D:\FPSC` |
| Python | 3.13.15 (only install) |
| pip | `pip.exe` blocked by Application Control; `python -m pip` works |
| Tesseract | not installed; winget available |
| Images | 2,974 JPGs, ~4.3 GB, `D:\FPSC\Images-by-Topic` |
| Groq key | not set yet |

## Decisions

1. **IMAGES_DIR = `D:\FPSC\Images-by-Topic`** - the copy inside the workspace. A second copy
   exists under Downloads; the workspace copy is used and never modified.
2. **PROJECT_DIR = `D:\FPSC`** - the project lives beside the images; `data/` holds all state.
3. **Python 3.13 accepted** instead of 3.10-3.12 (only interpreter installed). Versions are
   pinned in `requirements.txt`; if a package fails to install, swap to a lighter alternative
   and record it here.
4. **Embeddings:** ChromaDB's built-in ONNX `all-MiniLM-L6-v2` (384-d). The PC's
   Application Control policy blocks several compiled DLLs (`regex`, `kernels`, `mmh3`,
   `pip.exe`), so sentence-transformers and fastembed cannot run here. onnxruntime and
   tokenizers work, so ChromaDB's local ONNX embedding is used instead.
5. **Vector store:** ChromaDB persistent under `data/vector_store/`.
6. **LLM:** Groq, model resolved from the live model list at startup (never hardcoded).
7. **Web search:** `SearchProvider` interface; Tavily is the default provider
   (user supplies `SEARCH_API_KEY`).
8. **UI:** Gradio on `127.0.0.1:7860`, `share=False` - study material is never exposed.
9. **OCR:** Tesseract (`eng`), SHA-256 cache, bounded 4 workers, low-confidence pages flagged
   (default threshold 60) and excluded from generation until reviewed.
10. **No official weights/marking scheme are known.** The 20:80 split is used; topic weights,
    100-minute duration and negative marking are labelled practice defaults in the UI.

## Architecture

- `src/fpsc/` modular package (config, db, ingest, rag, llm, research, generation, exam,
  analytics, export, ui); files kept under ~400 lines.
- SQLite `data/fpsc.db` for questions, documents, pages, chunks metadata, exams, answers,
  results, usage history and the topic map.
- RAG pipeline: scan -> OCR -> clean -> chunk -> embed -> topic-filtered retrieval ->
  generation -> independent verification -> question bank.
- Bank-first exam assembly: the paper is built from verified bank questions plus
  on-demand generation for any shortage, then validated, shuffled and stored.

## Milestones

| # | Milestone | Status |
|---|---|---|
| 0 | Environment, folder scan, topic map, plan | complete |
| 1 | MVP: config/syllabus, DB, Groq, 20+80 blueprint, exam UI, marking, results | complete (live Groq call pending key) |
| 2 | OCR/RAG from Images-by-Topic, verification, document UI | complete (2,974 pages OCR'd, index rebuilt) |
| 3 | Web research, source citations, question bank screen | implemented (live search pending key) |
| 4 | Dedupe, analytics, recommendations, exports, backup, final report | complete |

## Open items

- `GROQ_API_KEY` (required for live generation and verification).
- `SEARCH_API_KEY` (required for live web research).
- Full OCR of all 2,974 pages (running; resumable).
