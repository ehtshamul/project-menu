# AGENTS.md - project state

## Current milestone

Phase 1 of the account-based upgrade is complete: local accounts, per-user isolation,
encrypted per-user API keys and the backend-key trial quota. Phases 2-6 (uploads, chat,
teacher/student modes, multi-format questions, custom-key UI polish) are next.
Milestones 0-4 of the original app remain implemented and live-tested; all 2,974 study
pages are OCR'd (154 flagged) and indexed.

## Phase 1 (accounts) - done

- `users` table (bcrypt passwords, roles, encrypted Groq key, trial counter) and
  `user_id` ownership on exams/templates; first admin claims pre-account data.
- Sign-in / registration gate; sidebar account + sign out; Settings account section
  (trial remaining, custom key save/remove, key source switch, change password).
- Per-user filtering for exams, history, analytics, unfinished tests and saved tests;
  ownership check when opening an exam.
- Trial quota: 5 AI actions with the backend key (`access.trial_requests`), then a
  clear message; a user-supplied key bypasses the trial.
- Tests: 106 passing (`python -m pytest`), including auth, isolation and quota tests.

## Phase 2 (personal documents) - done

- `documents` table (per-user uploads) and `document_pages.document_id`.
- Upload PDF/JPG/PNG/TXT with signature and size validation; files live under
  `data/users/<id>/documents/<doc>/`, never mixed with the shared library.
- Page-by-page processing: TXT pseudo-pages, image OCR, PDF text layer with OCR fallback,
  resumable page statuses, then chunking.
- Per-user Chroma collection (`fpsc_user_<id>`) for hard isolation plus scoped semantic search.
- My Documents page: upload and process in a background job, document list, page viewer,
  search, delete (DB rows + vectors + files).
- Study Material is admin-only; config `uploads.max_file_mb` (100) and `uploads.max_pages` (500).
- Tests: 111 passing (`python -m pytest`).

## Phase 3 (chat with documents) - done

- `conversations` + `messages` tables, scoped by `user_id`.
- `GroqClient.complete_chat` (plain chat completion reusing the model fallback and retry logic).
- RAG chat service: retrieval from the user's own collection, document/page scope, follow-up
  history, inline citations `[title, p. N]`, stored answers with source snippets.
- Chat page: conversation picker, new/delete chat, scope selector (all documents, one
  document, or general mode), chat history and source expanders.
- Chat polish: answers up to 3000 tokens with an explicit truncation notice, a 620 px
  scrollable history area, structured Markdown answers (headings, bullets, examples) and
  model HTML fragments (`<br>`, `<li>`, ...) normalised to clean Markdown before display.
- Tests: 125 passing (`python -m pytest`).

## Document-driven topics - done

- `document_topics` table; topics are extracted automatically when a document is
  processed (headings first, TF-IDF keyphrases as fallback; running headers filtered
  for long books).
- The Question Bank build section now lists only topics extracted from the signed-in
  user's documents; the FPSC syllabus builder moved to an admin-only section.
- Questions generated from documents are private to their author (`questions.user_id`),
  and bank views show only shared + own questions.
- Tests: 129 passing (`python -m pytest`).

## Chat improvements - done

- When nothing relevant is found (distance cutoff `chat.max_distance`), the assistant now
  gives a clearly labelled general explanation instead of a dead end.
- Longer answers (`chat.max_answer_tokens` 3600) with an explicit truncation notice.
- Feedback: rate chat answers (👍/👎 + comment), regenerate the last answer, and rate
  generated questions in the Question Bank.
- Personalisation: recent feedback and comments are injected into chat prompts, and
  down-voted comments guide question generation.
- Admins are not limited by the free trial; regular users get `access.trial_requests`.
- Tests: 136 passing (`python -m pytest`).

## Phase 4 (Teacher & Student modes) - done

- `Learning Modes` page: Teacher Mode and Student Mode side by side, per-mode sessions.
- Teacher Mode: explains in simple English with structure and examples, asks comprehension
  questions, marks the student's answers, adapts, and weaves in known weak areas.
- Student Mode: asks short-answer questions from the user's documents, grades free-text
  answers (verdict, score, feedback, model answer), asks the next question, and records
  missed topics in `learning_gaps`.
- Conversations carry a `mode` (chat / teacher / student); messages can store structured
  metadata (`meta_json`).
- Tests: 140 passing (`python -m pytest`).

## Phase 5 (multi-format questions & Q&A) - done

- `practice_items` + `practice_attempts` tables; generation supports MCQ, True/False,
  fill-in-the-blank, short answer and long answer from the user's documents.
- AI grading of free-text answers (verdict, score, feedback, model answer); objective
  questions are graded deterministically. Non-correct answers feed `learning_gaps`.
- Practice Questions page: generate by type/difficulty/count, answer and check each item,
  progress by question type, and ask your own question about the material.
- Tests: 146 passing (`python -m pytest`).

## Audit fixes - done

- Question usage is recorded when a test starts (first answer), not at creation;
  abandoning a test releases its questions; availability counts now match what exam
  selection can actually pick (`bank_counts(exclude_used=...)`).
- Vector index repaired and verified (8,601 chunks = 8,601 vectors, no orphans).
- Generation batch size honours `llm.generation_batch_size` (clamped to a safe max);
  bank generation errors are displayed; duplicate token threshold is configurable.
- Background jobs are tracked per user, so concurrent users no longer interfere.
- Daily automatic backups (rotated) plus manual backup; admin review queue with
  Approve/Reject for questions that could not be auto-verified.
- Tests: 151 passing (`python -m pytest`).

## Reservation lifecycle - done

- `question_reservations` table (one active reservation per question, enforced by
  the primary key). Exams reserve on creation, convert to `question_usage` on submit,
  and release on abandon; paused/resumable exams keep their reservations.
- Availability (shortage calculation and exam selection) now counts used **and**
  reserved questions, so both systems use identical eligibility rules.
- Concurrent assembly cannot reserve the same question: the reservation insert is in
  the exam transaction, failed attempts roll back, and assembly retries.
- Migration backfilled reservations for active exams and recorded conflicts and
  legacy-usage exams in `meta.reservations_backfilled` for manual review - nothing was
  auto-released.
- Vector indexing dashboard (chunks / indexed / missing / last success / last error),
  "Index missing chunks" and "Rebuild complete index" (backs up the database first),
  per-batch retry and persisted last-success metadata.
- Verifier now requires the cited evidence quote to actually appear in the retrieved
  text; duplicate detection classifies similarity and keeps same-wording questions with
  clearly different options; generation reports topic-wise results and supports cancel.
- Tests: 153 passing (`python -m pytest`).

## Document topic evidence fix

- `documents.search_documents` accepts a page range, filtered inside the Chroma
  query (`page_number $gte/$lte`) instead of discarding results afterwards.
- Document-topic generation now retrieves evidence from the topic's own pages;
  it widens the search if the range has no close match and distinguishes
  "document not indexed" from "no match for this topic".
- Tests: 156 passing (`python -m pytest`).

## Question generation reliability - done

- Generation retries once with a repair prompt; raw model output and drop reasons are
  logged; an all-invalid reply now raises a clear error instead of silently returning 0.
- File logging restored for both UIs via `fpsc/logging_setup.py` (was Gradio-only).
- Verifier retries once when its evidence quote does not appear in the retrieved text.
- Question selection and bank counts are scoped by user (`bank_scope`: all / shared / own),
  closing the gap where another user's questions could enter a mock test. The Mock Test
  page has a "Question source" selector.
- Re-verified 10 evidence-backed Needs Review questions: 7 became Verified, 2 stayed
  Needs Review, 1 hit a model JSON error (kept in review).
- Tests: 163 passing (`python -m pytest`).

## Release preparation (local)

- README rewritten for the Streamlit, account-based app; SETUP updated (Streamlit run
  command, SECRET_KEY, first admin account); `.env.example` documents SECRET_KEY;
  requirements add bcrypt and cryptography.
- 165 tests passing (`python -m pytest`).
- Not yet committed, pushed or deployed - waiting for explicit approval.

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
