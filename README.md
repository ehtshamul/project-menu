# FPSC Library Assistant

A local, account-based learning platform for the FPSC Library Assistant examination
(Part I English 20 marks + Part II Professional Test 80 marks), built with **Streamlit**,
SQLite, ChromaDB and the Groq API.

Upload your own study material, chat with it, learn with a teacher or practise with an
examiner, and generate mock tests from a verified question bank.

## Features

- **Accounts**: local sign-in with per-user isolation - documents, tests, chats and results
  are private to each account. First account is the admin.
- **Study material**: upload PDF, JPG/PNG or TXT; page-by-page OCR, text extraction,
  chunking and per-user vector indexing with a page viewer and topic extraction.
- **Chat with documents**: RAG answers with page citations, follow-ups, feedback and
  regenerate, plus a clearly labelled general-knowledge fallback.
- **Learning Modes**: Teacher Mode (explanations, comprehension checks, weak-area
  tracking) and Student Mode (questions, free-text grading, progress).
- **Practice Questions**: MCQ, True/False, fill-in-the-blank, short and long answers,
  graded with explanations.
- **Mock Tests**: 20 English + 80 Professional blueprint, difficulty and topic filters,
  question-source scoping, timer that starts on the first answer, autosave/resume,
  saved tests, unfinished-test tracking and balanced no-repeat selection.
- **Question Bank**: document-driven topic generation with independent verification,
  evidence-quote checking, duplicate detection, review queue and ratings.
- **Assessment tools**: AI teacher notes for mistakes, PDF assessment reports,
  performance analytics and study recommendations.
- **API keys**: the app owner's key is available as a small free trial (5 AI actions),
  then users can add their own Groq API key (stored encrypted).

## Quick start

```powershell
cd D:\FPSC
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# install Tesseract OCR, copy .env.example to .env and fill in GROQ_API_KEY
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open `http://127.0.0.1:8501` and create the first (admin) account.

## Configuration

`.env` (never committed):

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Backend key used for generation/verification and the free trial |
| `SEARCH_PROVIDER` / `SEARCH_API_KEY` | Optional web research (Tavily, Brave or Serper) |
| `IMAGES_DIR` | Folder with your scanned study pages |
| `TESSERACT_CMD` | Path to `tesseract.exe` |
| `SECRET_KEY` | Encrypts users' custom API keys (auto-generated locally if empty) |

Other settings (trial limit, upload limits, chat budgets, dedupe threshold) live in
`config/settings.yaml`.

## Privacy

Book-page excerpts used as context are sent to the Groq API, and search keywords to the
search provider. Everything else - OCR text, embeddings, vector store, database, results -
stays on this PC. The app runs on `127.0.0.1` and is never shared publicly by default.

## Honest limits

- These are practice questions, **not official FPSC past papers**.
- "Verified" means supported by retrieved evidence and cross-checked - not guaranteed correct.
- OCR can misread scans; low-confidence pages are flagged for review.
- The Groq free tier is rate-limited (tokens per minute and per day).

## Documentation

- `docs/SETUP.md` - installation
- `docs/TROUBLESHOOTING.md` - common problems
- `docs/PLAN.md` - architecture decisions
- `docs/FOLDER_SCAN_REPORT.md` - study material inventory
- `docs/TESTING_REPORT.md` - real test results and what is not yet tested
