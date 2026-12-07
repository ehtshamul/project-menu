# Setup

## Requirements

- Windows 10/11 (this project was built and tested on Windows with Python 3.13).
- Python 3.10 or newer.
- Tesseract OCR 5.x (system program).
- A Groq API key for question generation.
- Optional: a Tavily, Brave or Serper key for web research.

## 1. Get the project

Place the project folder anywhere, for example `D:\FPSC`. Your scanned pages live in
`Images-by-Topic` and are **never modified** by the app.

## 2. Create the virtual environment

```powershell
cd D:\FPSC
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

> If `pip.exe` is blocked by an Application Control policy (as on this PC), always use
> `python -m pip` instead of `pip`.

## 3. Install Tesseract

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
```

The default path is `C:\Program Files\Tesseract-OCR\tesseract.exe`.

## 4. Configure `.env`

Copy `.env.example` to `.env` and fill in:

```
GROQ_API_KEY=...
SEARCH_PROVIDER=tavily
SEARCH_API_KEY=...
IMAGES_DIR=D:\FPSC\Images-by-Topic
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
```

Never commit `.env`; it is already in `.gitignore`.

## 5. Prepare the study material

1. Open the app and go to **Study Material**.
2. Click **Rescan folder** to register the scans.
3. Click **Run OCR** with a batch limit (or leave it blank for all pages). The first full
   pass over ~3,000 pages takes a while; results are cached and the run is resumable.
4. Click **Build chunks**, then **Index embeddings**.

Or from the command line:

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m fpsc.ingest.pipeline
```

## 6. Run the app

Double-click `run_app.bat`, or:

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe app.py
```

The app opens at `http://127.0.0.1:7860` and is not shared publicly.

## 7. Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```
