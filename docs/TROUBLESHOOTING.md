# Troubleshooting

## Tesseract not found

Symptom: OCR pages fail with `tesseract is not installed or it's not in your PATH`.

Fix: install Tesseract (`winget install --id UB-Mannheim.TesseractOCR -e`) and set
`TESSERACT_CMD` in `.env`, e.g. `C:\Program Files\Tesseract-OCR\tesseract.exe`.

## Poor OCR quality

- Check **Study Material → Flagged pages**: low-confidence pages are listed with a preview.
- Reprocess a page with a different Tesseract PSM (3 for normal pages, 6 for a single block
  of text, 11 for sparse text).
- Very large scans are downscaled automatically; very small ones are upscaled.
- Force-include a page only after reading its extracted text.

## Groq key or rate-limit errors

- `GROQ_API_KEY is not set` - add it to `.env` and restart the app.
- HTTP 429 - the client backs off and retries automatically; large batches may take longer.
- Model retired - the app reads Groq's live model list at startup, so no model name is
  hardcoded. If generation still fails, check the Groq dashboard.

## Search API errors

- `SEARCH_API_KEY is not set` - web research is optional; add the key to enable it.
- Provider errors are shown in the progress log; book-based generation still works.

## Large-batch OCR is slow

OCR runs at roughly 5-10 seconds per page on this PC. Use the batch limit, keep the app
open, and let it run in chunks. Completed pages are cached by file hash, so nothing is
redone after a restart. The full run can also be started from the command line and left
running.

## Port already in use

Change `app.port` in `config/settings.yaml` (default 7860) or close the other app using it.

## Embedding install problems

On this PC, sentence-transformers/fastembed cannot run because the Application Control
policy blocks some compiled DLLs. The project uses ChromaDB's built-in ONNX MiniLM
embedding instead; no extra installation is needed. If the ONNX model download fails,
check your internet connection - it is cached under
`C:\Users\<you>\.cache\chroma\onnx_models`.
