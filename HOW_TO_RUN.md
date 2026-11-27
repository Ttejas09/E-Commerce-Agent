# How to Run — Anticipatory Commerce Agent

This guide walks you through running the Anticipatory E-Commerce Agent, including the **FastAPI Backend Server**, the **React 19 / Vite Frontend**, and the **Benchmark Evaluation Suite**.

---

## 1. Quick Start

The application consists of two communicating services:
- **Backend API (FastAPI + Uvicorn):** `http://127.0.0.1:8000` (API Docs: `http://127.0.0.1:8000/docs`)
- **Frontend UI (React + Vite):** `http://localhost:5173`

When running `npm run build` in `frontend/`, FastAPI also serves the compiled static bundle directly at `http://127.0.0.1:8000/`.

---

## 2. Prerequisites

- **Python**: Version 3.10+
  - Core agent (`agent/agent.py`) uses Python standard library only.
  - Backend dependencies (`fastapi`, `uvicorn`, `pydantic`, etc.): `pip install -r requirements.txt`
- **Node.js**: Version 18+ and `npm`

---

## 3. Starting the Backend Server

### Windows (PowerShell):
```powershell
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

### Linux / macOS:
```bash
python3 -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

---

## 4. Starting the Frontend UI

Open a second terminal in `frontend/`:

```bash
cd frontend
npm run dev -- --host --port 5173
```

Or build and run the preview bundle:

```bash
cd frontend
npm run build
npm run start
```

Open **[http://localhost:5173](http://localhost:5173)** (Vite proxies `/health`, `/agent/*`, and `/products/*` to `http://127.0.0.1:8000`).

---

## 5. Testing Frontend Features

1. **Word-by-Word Live Streaming:**
   - Type in the input box at the bottom.
   - As soon as you press **Space**, the completed word moves up into the typographic transcript and streams immediately to the agent.
2. **Live Voice Input:**
   - Click the **Microphone** button next to the input box and speak (e.g., *"denim jacket extra small black"*).
3. **Descriptor Vibes & Style Badges:**
   - Material and style modifiers (e.g., `denim`, `corduroy`, `canvas`) retain descriptive focus and highlight with purple **Style / Vibe** badges in the transcript and appear under **Descriptor Vibes**.
4. **Anticipatory Next-Constraint Suggestions:**
   - When candidate results are present, click `+ size ...` / `+ under ...` chips or press **Tab** to append suggested constraints.
5. **Sample Queries & Replay:**
   - Click any sample chip (`Hinglish`, `correction`, `late constraint`, `plain accumulation`) to stream word by word, or click **Replay** to re-stream the last query at the configured pace slider.

---

## 6. Running Unit Tests & Benchmark Evaluation

```bash
# Unit test suite (agent/tests)
python -m unittest discover -s agent/tests

# Official dev.jsonl evaluation (300 requests)
python evaluate.py --agent agent/agent.py --data dev.jsonl
```
