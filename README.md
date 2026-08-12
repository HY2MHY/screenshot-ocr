# screenshot-ocr — Batch OCR with Local Vision Model

Batch-OCR screenshots on the Desktop with a **local** vision LLM
(Ollama `qwen2.5vl:3b-16k`), redact sensitive regions, and archive results
into an Obsidian vault by day.

- **Local-only**: all inference runs on the local Ollama instance — no image
  ever leaves the machine
- **Sensitive-data redaction**: OCR text is masked before writing
- **Resume-safe**: incremental runs (`--limit`, `--dry-run`) so a long batch
  can be interrupted and continued

## Usage

```bash
python3 ingest.py             # full batch
python3 ingest.py --limit 5   # first 5 images (test)
python3 ingest.py --dry-run   # scan only, no OCR
```

## Stack

Python, urllib (no external deps), Ollama API, jieba-free local pipeline.

*Personal tool; `results.json` and run logs (which contain personal OCR
output) are intentionally not committed.*
