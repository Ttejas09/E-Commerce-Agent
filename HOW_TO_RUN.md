# How to Run — Anticipatory Commerce Agent (Round 1)

---

## 1. Prerequisites

- **Core Evaluation (`evaluate.py`):** Python 3.9+ standard library only (tested on Python 3.14; zero third-party dependencies).
- **FastAPI Backend (`api/`):** Python virtual environment `.venv` (`fastapi`, `uvicorn`, `pydantic`, `httpx` listed in [requirements.txt](requirements.txt)).
- **React Demo UI (`frontend/`):** Node.js 18+ and `npm`.

---

## 2. Run Official Evaluation & Robustness Suites (Stdlib Only)

```bash
# Official 300-request dev evaluation + generate Round 1 submission log
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data dev.jsonl --log data/dev_results.jsonl

# Stratified tune & holdout splits
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data data/tune.jsonl
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data data/holdout.jsonl

# External (Ionio, Amazon ESCI), synthetic OOD & 9 perturbation suites (2,818 queries)
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/eval_perturbations.py --strict

# Automated unit & compliance tests (51 stdlib tests pass bare; 5 FastAPI parity tests run in .venv)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s agent/tests -v
```

---

## 3. Full Test Suite, Parity & Schema Contract (`.venv`)

```bash
# First-time .venv setup (if not already created)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Run all 56 automated tests including REST/WebSocket/CLI parity
.venv/bin/python -B -m unittest discover -s agent/tests

# Regenerate Draft 2020-12 JSON Schema -> shared/api_contract.json
.venv/bin/python -B -m api.generate_contract

# Regenerate static offline vocabularies -> agent/vocab_snapshot.json
python3 -B scripts/build_vocab.py
```

---

## 4. Launch Full-Stack Demo (Backend + React UI)

First install frontend packages once (if `frontend/node_modules` is not present):

```bash
cd frontend && npm install && cd ..
```

Then start both servers with a single command:

- **Linux / macOS:** `./run.sh`
- **Windows (PowerShell):** `.\run.ps1` (or double-click `run.bat`)

Or launch manually in separate terminals:
- **Backend (`:8000`):** `.venv/bin/python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload` (`http://localhost:8000/docs`)
- **Frontend (`:5173`):** `cd frontend && npm run dev` (`http://localhost:5173`)
