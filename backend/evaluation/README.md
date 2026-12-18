# ResearchGraph AI — Real-World Academic Evaluation

This directory separates **real-world open-access academic evaluation** from the deterministic synthetic evaluation harnesses (`backend/rag_eval.py`, `backend/graph_eval.py`, `backend/research_workflow_eval.py`).

## Files

- `corpus_manifest.json` — Open-access arXiv papers (Vaswani 2017, Lewis 2020, Edge 2024) with canonical arXiv/DOI metadata, license notes, and local PDF checksum fields.
- `gold_annotations.json` — Human-curated ground-truth entities, relationships, comparison dimensions, and cross-paper evaluation queries (never auto-filled by the evaluated LLM).
- `run_real_eval.py` — Validates staged local PDFs, verifies SHA-256 integrity, reports missing prerequisites cleanly without fabricating metrics, and runs local extraction/chunking telemetry once PDFs are staged.

## Running Offline Readiness Check

```bash
python -m backend.evaluation.run_real_eval
```
