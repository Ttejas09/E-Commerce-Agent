# How to Run — Anticipatory Commerce Agent (Round 1)

---

## 1. Prerequisites

- **Core Evaluation (`evaluate.py`):** Python 3.9+ standard library only (tested on Python 3.14; zero third-party packages).
- **FastAPI Backend (`api/`):** Python virtual environment `.venv` (`fastapi`, `uvicorn`, `pydantic`, `httpx` listed in [requirements.txt](requirements.txt)).
- **React UI (`frontend/`):** Node.js 18+ and `npm`.

---

## 2. Run Official Round 1 Evaluation & Tests (Stdlib Only)

```bash
# Official 300-request dev evaluation + generate Round 1 submission --log
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data dev.jsonl --log data/dev_results.jsonl

# Stratified tune & holdout splits
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data data/tune.jsonl
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data data/holdout.jsonl

# External (Ionio, Amazon ESCI), synthetic OOD & 9 perturbation suites
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/eval_perturbations.py --strict

# Automated unit, compliance & Rezolve tests (57 stdlib tests pass; 5 FastAPI parity tests skip outside .venv)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s agent/tests -v
```

---

## 3. Full Parity Suite & Contract Generation (`.venv`)

```bash
# First-time .venv setup (if not already present)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Run all 62 tests including REST/WebSocket/CLI parity
.venv/bin/python -B -m unittest discover -s agent/tests

# Regenerate Draft 2020-12 JSON Schema -> shared/api_contract.json
.venv/bin/python -B -m api.generate_contract

# Regenerate static offline vocabularies -> agent/vocab_snapshot.json
python3 -B scripts/build_vocab.py
```

---

## 4. Provision & Test Live Rezolve Labs Knowledge Base

```bash
export REZOLVE_API_KEY="your-rezolve-api-key"

# 1. Create Knowledge Base, upload catalogue.csv, poll until ready
python3 -B scripts/setup_rezolve_kb.py

# 2. Export returned KB ID and run 18-query live conformance & latency probe
export REZOLVE_KB_ID="returned-kb-id"
python3 -B scripts/probe_rezolve.py
```

When `REZOLVE_API_KEY` and `REZOLVE_KB_ID` are set, `Agent` defaults to `REZOLVE_MODE=hybrid` (local structured exact queries + Rezolve semantic search for missing-category/fallback queries) with automatic circuit-breaker fallback to `tools.search()`. Override with `export REZOLVE_MODE=primary` after verifying `probe_rezolve.py`.

---

## 5. Launch Full-Stack Demo (Backend + UI)

- **Linux / macOS:** `./run.sh`
- **Windows (PowerShell):** `.\run.ps1`

Or launch manually:
- **Backend (`:8000`):** `.venv/bin/python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload` (`http://localhost:8000/docs`)
- **Frontend (`:5173`):** `cd frontend && npm install && npm run dev` (`http://localhost:5173`)
