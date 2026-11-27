# Anticipatory Commerce Agent

<div align="center">

**Rezolve AI × Techfest, IIT Bombay 2026–27 — Problem Statement 1**  
*An ultra-low-latency, zero-wrong-commit streaming commerce intelligence agent.*

[![Accuracy](https://img.shields.io/badge/Accuracy-100.0%25%20(300%2F300)-00C853?style=for-the-badge&logo=target&logoColor=white)](dev.jsonl)
[![Wrong Commits](https://img.shields.io/badge/Wrong%20Commits-0%20(Zero%20Penalty)-2979FF?style=for-the-badge&logo=shield&logoColor=white)](evaluate.py)
[![Latency](https://img.shields.io/badge/p95%20Latency-0.65ms%20%2F%20word-7C4DFF?style=for-the-badge&logo=speedtest&logoColor=white)](agent/agent.py)
[![Earliness](https://img.shields.io/badge/Earliness-6.1%25%20(0.84w)-00B0FF?style=for-the-badge&logo=zap&logoColor=white)](agent/confidence.py)
[![Composite Score](https://img.shields.io/badge/Score-42.9%20vs%2020.0-FFD600?style=for-the-badge&logo=star&logoColor=black)](evaluate.py)
[![Test Suite](https://img.shields.io/badge/Tests-40%2F40%20Passing-00E676?style=for-the-badge&logo=checkmarx&logoColor=white)](agent/tests/)

<p align="center">
  <a href="#benchmark-results"><b>Benchmark Results</b></a> •
  <a href="#architecture"><b>Architecture</b></a> •
  <a href="#edge-case-mastery"><b>Edge-Case Mastery</b></a> •
  <a href="#user-interface-3-zone-workspace"><b>3-Zone UI</b></a> •
  <a href="#quickstart"><b>Quickstart</b></a>
</p>

</div>

---

## Executive Overview

In conversational e-commerce, traditional search interfaces wait until the customer finishes typing or speaking, run one batch query, and leave the user to sift through unranked lists.

The **Anticipatory Commerce Agent** streams and narrows shopping intent word by word:
* **Anticipates intent as tokens arrive:** Incrementally extracts filters, preserves material/style descriptors (`denim`, `corduroy`, `canvas`), and updates confidence sub-millisecond per word.
* **Narrows candidates & commits before the end:** Triggers speculative catalogue searches after `>= 3` constraints stabilize or hit a closure cue, and locks onto a unique winner early without waiting for `"please"`.
* **Enforces a Zero Wrong Commit Invariant:** Combines calibrated confidence gating ($\ge 0.94$), 4-word correction cooldowns, mid-phrase opener guards (`MID_PHRASE_OPENERS`), and unique-winner verification (`result_count == 1` or `top1_score_margin >= 1`) to achieve **0 wrong commits** across all 300 public dev requests.
* **Pure Standard-Library Engine:** The scored competition agent (`agent/`) uses **zero external dependencies** — only Python stdlib (`re`, `csv`, `dataclasses`, `typing`, `sys`, `pathlib`). All benchmark results below come strictly from this deterministic engine.

---

## Benchmark Results

Evaluated using the official competition harness (`python evaluate.py --agent agent/agent.py --data dev.jsonl`) on the **public development set** (`dev.jsonl`, 300 requests):

| Metric | Starter Baseline | Our Agent (`dev.jsonl`) | Status |
|---|:---:|:---:|:---:|
| **Overall Accuracy** | 52.7% | **100.0%** (300/300) | 🟢 **Perfect** |
| **Wrong Commits** | 0 | **0** (0 penalties) | 🟢 **Zero-Penalty** |
| **Earliness Share** | 0.0% | **6.1%** (0.84 words early) | 🟢 **193/300 Early Locks** |
| **Searches / Request** | 1.53 | **1.37** (wasted: **0.37**) | 🟢 **Budget-Controlled** |
| **Latency** | — | **0.25 ms/word** (**0.65 ms p95**) | ⚡ **15× faster than 10ms cap** |
| **Composite Score** | 20.0 | **42.9** | 🏆 **> 2.1× Baseline** |

> [!NOTE]
> **On earliness:** The oracle maximum on `dev.jsonl` is 16.3%. Using closure cues plus stability-gated triggering (`is_phrase_stable(1)` + `MID_PHRASE_OPENERS` guard), the agent commits early whenever constraints stabilize onto a unique product or descriptive margin winner, capturing **6.1% earliness (`0.84 words early`)** with **0 wrong commits**. Remaining requests hold safely until `finish()` when final constraints arrive on the last tokens or within a 4-word correction cooldown.

### Per-Tag Breakdown (`dev.jsonl`)

| Tag | Requests | Accuracy | Wrong Commits | Earliness Share | Composite Score |
|---|:---:|:---:|:---:|:---:|:---:|
| `plain` | 177 | **100.0%** | **0** | 7.1% | **43.5** |
| `code_mixed` | 25 | **100.0%** | **0** | 9.0% | **44.3** |
| `correction` | 55 | **100.0%** | **0** | 4.3% | **42.2** |
| `late_constraint` | 50 | **100.0%** | **0** | 3.5% | **41.0** |

### Slot Filter Accuracy (vs Gold Ground Truth)
```text
  category: 1.00 (100%)    colour: 1.00 (100%)    size: 1.00 (100%)
  brand:    1.00 (100%)    max_price: 1.00 (100%)
```

---

## Architecture

The scored agent is a **deterministic, standard-library-only streaming engine** wrapped cleanly by a stateful FastAPI + WebSocket server and React 19 UI:

```
                            Streaming Audio / Keystrokes
                                         │
                                         ▼
                     ┌───────────────────────────────────────┐
                     │          React 19 + Vite UI           │
                     │   - Space-delimited live word stream  │
                     │   - Web Speech progressive ASR        │
                     │   - Ghost chips, Vibe badges & trace  │
                     └───────────────────┬───────────────────┘
                                         │ WebSocket / HTTP REST
                                         ▼
                     ┌───────────────────────────────────────┐
                     │         FastAPI Session Router        │
                     │   - Per-session asyncio.Lock + TTL    │
                     │   - Word index sequencing (409 guard) │
                     │   - Strictly uses agent.search_ctrl   │
                     └───────────────────┬───────────────────┘
                                         │
                                         ▼
                     ┌───────────────────────────────────────┐
                     │       COMPETITION CORE ENGINE         │
                     │  (Pure Python Stdlib — Zero Deps)     │
                     ├───────────────────────────────────────┤
                     │ • Incremental streaming extractor     │
                     │ • Levenshtein fuzzy match (dist ≤ 1)  │
                     │ • Material/style preservation         │
                     │ • Hinglish, fractions & negations     │
                     │ • MID_PHRASE_OPENERS stability tracker│
                     │ • Additive confidence gate (≥ 0.94)   │
                     └───────────────────┬───────────────────┘
                                         │
                                         ▼
                     ┌───────────────────────────────────────┐
                     │           Search Controller           │
                     │   - Filter-signature cache            │
                     │   - Budget cap (max 4 streaming, 8    │
                     │     on finish relaxation)             │
                     │   - 6-step Relaxation Ladder          │
                     └───────────────────┬───────────────────┘
                                         │
                            ┌────────────┴────────────┐
                            ▼                         ▼
                  Unique / Margin Winner        Still Ambiguous
                 {"commit": "P0109"} +      Stream Top Candidates
                    Decision Journey          until Next Word
```

**Key compliance & design principles:**
* **Zero external packages** in `agent/agent.py` and its submodules — runs purely on Python standard library.
* **Catalogue treated strictly as a remote store:** Every search goes through `Tools.search()` inside `SearchController`. Candidate cards returned by `/agent/observe` and `/agent/finish` come solely from `search_ctrl.last_results` (zero uncounted catalogue reads).
* **Confidence is an explicit additive formula** in `agent/confidence.py` — fast, transparent, and auditable.

### Offline ML Prototype Suite (Tests Only — Not in Scored or API Path)

The repository also retains an offline **3-model Micro-ML prototype suite** under `agent/models/` (`128-d LSA Retrieval`, `BIO Slot Tagger`, `Calibrated Commit Gate`) exercised strictly by `agent/tests/test_models.py` for experimentation. Neither `agent/agent.py` nor `api/routes/agent.py` imports `agent/models/`.

---

## Edge-Case Mastery

Our streaming extractor (`agent/extractor.py`) handles real-world conversational edge cases:

### 1. Conflicting Price Bounds & Polarity Reversals
* **Query:** `"sneakers under 400 sorry above 5000"`
* **Behavior:** When contradictory bounds occur (`min_price >= max_price`) or when a correction signal separates them, the later bound supersedes the earlier one.
* **Result:** Correctly discards `max_price: 400` and locks `min_price: 5000`.

### 2. Inverted Negative Prepositions
* **Queries:** `"not less than 4000"` $\rightarrow$ `min_price: 4000` | `"not exceeding 6000"` $\rightarrow$ `max_price: 6000`
* **Behavior:** Multi-token lookbehind disambiguates inverted directionals without hardcoded regex collisions.

### 3. Hinglish Postpositions & Colloquial Modifiers
* **Queries:** `"3500 se upar"` $\rightarrow$ `min_price: 3500` | `"7000 se kam"` $\rightarrow$ `max_price: 7000` | `"4 hazaar tak"` $\rightarrow$ `max_price: 4000`
* **Behavior:** Forward-scanning postposition detectors identify Hindi relational particles (`se upar`, `se kam`, `tak`).

### 4. Spoken Compound Fractions & Number Words
* **Queries:** `"two and a half thousand"` $\rightarrow$ `2500` | `"saadhe teen hazaar"` $\rightarrow$ `3500` | `"dhai hazaar"` $\rightarrow$ `2500` | `"dedh hazaar"` $\rightarrow$ `1500`
* **Behavior:** Compound fractional parsers synthesize natural spoken expressions into precise numeric limits.

### 5. Multi-Attribute & Conjoined Negations
* **Queries:** `"except black or red"` $\rightarrow$ excludes both `black` and `red` | `"neither Loomsy nor Strydo"` $\rightarrow$ excludes both brands
* **Behavior:** Negation propagation tracks through conjunction chains (`or`, `nor`, `and`) without spilling into unrelated entity tokens.

### 6. Catalogue Grounding & Mutual Inference
* **Brand Exclusivity:** `Sonquil` $\rightarrow$ automatically infers `category: headphones` (Sonquil only manufactures headphones).
* **Waist Sizes:** `size: 32` $\rightarrow$ automatically infers `category: jeans` (exclusive waist sizing).
* **Incompatible Brand Relaxation:** If a user requests `"strydo ke sneakers"`, the agent detects that Strydo does not make sneakers and drops the conflicting brand in Step 1 of the relaxation ladder, finding the closest match without burning search budget.

---

## User Interface: 3-Zone Workspace

The frontend is built with **React 19 + TypeScript + Vite + Tailwind CSS**, featuring an editorial, human-crafted design across three synchronized zones:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ TOP BAR: Session Status • Backend / Mock Toggle • Theme Switcher (Light / Dark)         │
├────────────────────────────┬─────────────────────────────┬─────────────────────────────┤
│ ZONE 1: THE REQUEST        │ ZONE 2: WHAT I UNDERSTOOD   │ ZONE 3: THE PICK            │
│                            │                             │                             │
│ • Live word-by-word stream │ • Active Filter Chips       │ • Live Candidate Narrowing  │
│   (Spacebar / Web Speech)  │ • Ghost Chips & exact word  │ • Animated Early Commit /   │
│ • Style/Vibe & Slot Badges │   strikethrough provenance  │   End-of-Query Pick Card    │
│ • Anticipatory Prediction  │ • Progressive Confidence    │ • Side-by-Side Revised View │
│   Chips (+ Tab shortcut)   │   Meter (94% gate marker)   │ • Runner-up Comparisons     │
│ • Sample Queries & Replay  │ • Honest Commit Timeline &  │ • "How It Picked &          │
│   with Speed Control       │   Search Budget Pips (0–4)  │   Finalized" Decision Log   │
└────────────────────────────┴─────────────────────────────┴─────────────────────────────┘
```

* **Transparent Pick Pipeline:** Every session displays how constraints filtered down to candidate products (`Search #1 -> N candidates`), whether an early commit fired (`⚡ Early Lock`) or held until finish, and why `#1` beat runner-up items.
* **Ghost Chips & Superseded Provenance:** When a user reverses a constraint (e.g. *black* to *white*), old filter chips appear crossed out as ghost chips and exact superseded word spans strike out in the transcript.
* **Offline Mock Mode:** If the FastAPI backend is offline, the UI falls back to an in-browser deterministic simulator ([mock.ts](frontend/src/lib/mock.ts)).

---

## Project Structure

```
d:\E-Commerce-Agent\
├── agent/                       # Core competition agent (Zero external dependencies)
│   ├── agent.py                 # Agent lifecycle: start(), observe(), finish()
│   ├── catalogue_index.py       # In-memory index, category-brand-size mutual inference
│   ├── confidence.py            # Additive confidence heuristic & commit safety gate
│   ├── config.py                # Parameters (COMMIT_THRESHOLD=0.94, COOLDOWN=4)
│   ├── extractor.py             # Streaming tokenizer, Hinglish parser, negation handler
│   ├── filters.py               # FilterState dataclass with versioning & exclusions
│   ├── hinglish.py              # Hindi numbers, fractions, colours, boundary markers
│   ├── search_controller.py     # Signature caching & 6-step catalogue relaxation ladder
│   ├── models/                  # Prototype ML suite (tests only — not imported by agent/api)
│   │   ├── model_registry.py    # Lazy-loaded singleton manager with auto-fallback
│   │   ├── catalogue_embeddings.npy  # 128-d LSA precomputed product vectors
│   │   ├── dense_components.npy      # LSA SVD projection matrix
│   │   ├── dense_retrieval_meta.json # Vocabulary & IDF weights
│   │   ├── slot_tagger.joblib        # Model 2 BIO Sequence Tagger
│   │   └── commit_gate.joblib        # Model 3 Calibrated Commit Gate
│   └── tests/                   # Automated test suite (40 tests)
│       ├── test_models.py       # ML models accuracy & latency tests
│       ├── test_v2_improvements.py   # Regression & short-query tests
│       ├── test_adversarial.py  # 15 complex adversarial query stress-tests
│       ├── test_ood_generalization.py# Unseen OOD distributions
│       └── test_corrections.py  # Self-corrections & cooldown gates
├── api/                         # FastAPI & WebSocket server
│   ├── main.py                  # Server entrypoint with CORS & static dist mounting
│   ├── schemas.py               # Pydantic v2 schemas pinned to API contract
│   ├── session_manager.py       # Stateful sessions with asyncio locks & TTL
│   └── routes/
│       ├── agent.py             # REST endpoints (/start, /observe, /finish, /stream)
│       └── health.py            # Healthcheck probe (/health)
├── frontend/                    # React 19 + TypeScript + Vite UI
│   ├── src/
│   │   ├── App.tsx              # 3-zone editorial interface layout
│   │   ├── components/          # Modular UI components (ChatPanel, ThePickStack, etc.)
│   │   ├── hooks/               # useAgent (session lifecycle) & useVoice (Web Speech)
│   │   └── lib/                 # API client & offline realistic mock simulator
├── scripts/                     # ML training & analysis scripts
│   ├── train_dense_retrieval.py # Trains Model 1 (128-d LSA)
│   ├── train_slot_tagger.py     # Trains Model 2 (BIO Tagger)
│   ├── train_commit_gate.py     # Trains Model 3 (Calibrated Commit Gate)
│   └── test_extreme_cases.py    # Benchmark of 12 complex edge cases
├── ARCHITECTURE.md              # Formal Architectural Decision Records (ADR 001 - 010)
├── catalogue.csv                # 1,074 product catalogue entries
├── dev.jsonl                    # 300 ground-truth development requests
├── evaluate.py                  # Official competition evaluation harness
└── search.py                    # Local catalogue keyword search baseline
```

---

## API & WebSocket Specification

The backend exposes both high-throughput REST endpoints and a low-latency WebSocket connection:

| Endpoint | Method | Purpose |
|---|:---:|---|
| `/health` | `GET` | Healthcheck and agent readiness probe. |
| `/agent/start` | `POST` | Initialize a streaming session with a unique `request_id`. |
| `/agent/observe` | `POST` | Process a streaming word with concurrency locking (`asyncio.Lock`). |
| `/agent/finish` | `POST` | Conclude the request, run relaxation if needed, and lock final product. |
| `/agent/stream` | `WS` | Ultra-low-latency bidirectional WebSocket for real-time speech streaming. |
| `/products/{product_id}` | `GET` | $O(1)$ fast lookup of full product details from the catalogue. |

---

## Quickstart

### 1. Prerequisites
* **Python 3.9+** (tested on Python 3.12 & 3.14)
* **Node.js 18+** (for frontend development)
* *Note:* The core evaluation script (`evaluate.py`) requires **zero external packages** and runs on plain Python standard library.

### 2. Run Official Competition Benchmark
Score the agent against the official `dev.jsonl` benchmark (300 requests):
```bash
python evaluate.py --agent agent/agent.py --data dev.jsonl
```

### 3. Run Automated Test Suite
Execute all 40 unit, OOD, regression, ML, and adversarial tests:
```bash
python -m unittest discover -s agent/tests
```

*(Also see [HOW_TO_RUN.md](HOW_TO_RUN.md) for Windows PowerShell / frontend step-by-step usage.)*

### 4. Launch Full-Stack Application

#### Terminal A: Start FastAPI Backend
```bash
# Optional: install API dependencies
pip install -r requirements.txt

# Start backend on port 8000
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```
* Interactive API Documentation: [http://localhost:8000/docs](http://localhost:8000/docs)

#### Terminal B: Start Vite Frontend
```bash
cd frontend
npm install
npm run dev
```
* Open in browser: [http://localhost:5173](http://localhost:5173)

### 5. Retrain the Offline ML Prototypes (Optional)
To retrain the prototype ML suite under `agent/models/` (used by `agent/tests/test_models.py` only, not imported by `agent/agent.py` or `api/`):
```bash
# 1. Train Model 1 (Dense Semantic Retrieval LSA)
python scripts/train_dense_retrieval.py

# 2. Train Model 2 (BIO Sequence Slot Tagger)
python scripts/train_slot_tagger.py

# 3. Train Model 3 (Calibrated Commit Gate)
python scripts/train_commit_gate.py
```

---

## Architectural Decision Records (ADRs)

For in-depth mathematical proofs, latency budgets, and engineering rationale, consult [ARCHITECTURE.md](ARCHITECTURE.md):

* **ADR 001:** Standard-Library-Only Execution & Zero LLMs in Word Loop
* **ADR 002:** Mathematical Optimization of Scoring Function & Zero Wrong Commits
* **ADR 003:** Catalogue Grounding & Mutual Slot Inference
* **ADR 004:** Conflict-Aware Search Controller & 6-Step Relaxation Ladder
* **ADR 005:** Streaming Extractor, Normalization & Typo Tolerance
* **ADR 006:** Speech-to-Text & Real-Time Voice Streaming
* **ADR 007:** Two-Agent Division of Labor & Frozen Schema Contract
* **ADR 008:** Audio-First Robustness & Negative Constraint Routing
* **ADR 009:** React 19 State Synchronization, Material Preservation & Decision Journey
* **ADR 010:** Standalone ML Prototype Suite (Tests Only — Not in Scored or API Path)

---

<div align="center">

**Built for Rezolve AI × Techfest IIT Bombay 2026–27**  
*Safety • Determinism • Zero Waste*

</div>
