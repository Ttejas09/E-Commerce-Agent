# Anticipatory Commerce Agent — Round 1 Submission

**Rezolve AI x Techfest, IIT Bombay 2026–27 — Challenge 1 (Problem Statement 1)**  
*Ultra-low-latency, standard-library streaming commerce agent with zero wrong commits.*

---

## Round 1 Readiness & Benchmark Scorecard

Measured after final code freeze with `PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py` (Python standard library only inside `agent/`) and `scripts/eval_perturbations.py --strict`:

| Suite | N | Baseline Acc | Agent Acc | Wrong Commits | Earliness Share | Searches / Req | Latency (mean / p95) | Baseline Score | Agent Score |
|---|---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `dev.jsonl` | 300 | 0.527 | **1.000** | **0** | 3.7% (0.51w / 16.3% oracle) | **1.00** (0.00 wasted) | 0.17 / 0.41 ms/word | 20.0 | **42.2** |
| `data/tune.jsonl` | 200 | 0.510 | **1.000** | **0** | 3.8% | **1.00** | 0.17 / 0.42 ms/word | 19.1 | **42.3** |
| `data/holdout.jsonl` | 100 | 0.560 | **1.000** | **0** | 3.4% (0.48w / 15.4% oracle) | **1.00** (0.00 wasted) | 0.18 / 0.44 ms/word | 21.8 | **42.0** |
| `data/external_ionio.jsonl` | 180 | — | **1.000** | **0** | 0.1% | 1.03 | 0.21 ms/word | — | **40.0** |
| `data/external_esci.jsonl` | 100 | — | **1.000** | **0** | 0.0% | 1.08 | 0.15 ms/word | — | **39.8** |
| `data/synthetic_heldout.jsonl` | 120 | — | **1.000** | **0** | 1.4% | **1.00** | 0.18 ms/word | — | **40.8** |

All 9 deterministic label-preserving perturbation suites (`swapped_closures`, `stripped_punctuation`, `standalone_em_dashes`, `reordered_clauses`, `conversational_filler`, `material_negation`, `hindi_teens`, `price_format_variants`, `asr_noise`) pass at **1.000 accuracy**, **0 wrong commits**, and **1.000 slot accuracy** (`SCORE 41.5 – 42.7`).

### `dev.jsonl` Per-Tag Breakdown & Slot Accuracy

| Tag | N | Accuracy | Wrong | Earliness | Score |
|---|---:|:---:|:---:|:---:|:---:|
| `plain` | 177 | 1.000 | 0 | 4.2% | 42.5 |
| `code_mixed` | 25 | 1.000 | 0 | 3.3% | 42.0 |
| `correction` | 55 | 1.000 | 0 | 2.9% | 41.7 |
| `late_constraint` | 50 | 1.000 | 0 | 2.8% | 41.7 |

Final last-word slot accuracy (`dev.jsonl`, `tune.jsonl`, `holdout.jsonl`, `external_ionio.jsonl`, `external_esci.jsonl`, `synthetic_heldout.jsonl`): **`1.000`** across `category`, `colour`, `size`, `brand`, `max_price`, and `min_price`.

---

## Key Engineering Highlights

1. **Zero Wrong Commits & Reserved Search Budget ([confidence.py](agent/confidence.py), [search_controller.py](agent/search_controller.py)):**
   - `ConfidenceEngine` requires strict unanimity before committing early during `observe()`: `result_count == 1` (`not hasMore` via Rezolve), zero active cooldown, closure cue present, confidence `>= 0.94`, and commit-once discipline. Preserves commit confidence across trailing polite tokens (`"thanks"`).
   - `SearchController` reserves a final search out of `max_searches` (`observe_budget = max_searches - 1`), caches exact and 7-step relaxation queries, syncs `searches_used` with `tools.searches`, and avoids wasted re-searches when newly negated material tokens already exclude nothing on a unique committed product.

2. **Pure-Prefix Extraction & Strict Compliance ([extractor.py](agent/extractor.py), [filters.py](agent/filters.py), [catalogue_index.py](agent/catalogue_index.py)):**
   - Pure-prefix parsing with original 1-based word indices, em-dash/comma segmentation, Hinglish numbers/teens (`terah sau`) & spoken fractions (`saadhe`, `dhai`, `two and a half thousand`), INR currency parsing (`₹1,500/-`, `Rs.1500/-`, `₹199`, `1000-2000`), inverted price bounds (`not less than`, `not exceeding`), safe `'no'` correction vs. distant negation disambiguation, coordinated negation (`except black or red`, `not suede`), and category-consistent size validation.
   - Pre-built taxonomy vocabularies in [vocab_snapshot.json](agent/vocab_snapshot.json) ensure runtime `Agent` never opens `catalogue.csv` or any dataset file, verified automatically by [test_compliance.py](agent/tests/test_compliance.py).

3. **Rezolve Labs Integration ([rezolve_client.py](agent/rezolve_client.py), [setup_rezolve_kb.py](scripts/setup_rezolve_kb.py), [probe_rezolve.py](scripts/probe_rezolve.py)):**
   - Standard-library HTTP client (`RezolveClient`) supporting Knowledge Base provisioning (`POST /developer-platform/knowledge-bases`, CSV document upload & readiness polling) and Product Discovery (`POST /product-discovery/search`, `price_lte`/`price_gte` filters, `hitCount`/`hasMore` uniqueness gating, idle keep-alive reconnects without phantom credits, failure-threshold circuit breaker, and `tools.record_search(1)` accounting).
   - Defaults to `hybrid` mode when `REZOLVE_API_KEY` and `REZOLVE_KB_ID` are set (local exact structured searches + Rezolve routing on missing-category / semantic fallback queries; switchable via `REZOLVE_MODE=primary` after running `scripts/probe_rezolve.py`).

4. **REST / WebSocket API Parity & React Demo ([api/main.py](api/main.py), [api/routes/agent.py](api/routes/agent.py)):**
   - `/agent/start`, `/agent/observe`, `/agent/finish`, and `/agent/stream` share a thread-offloaded (`asyncio.to_thread`), `asyncio.Lock`-protected execution path backed solely by `Agent.get_state_snapshot()` — bit-exact parity with `evaluate.py`, root `GET /products/{product_id}`, flat `ErrorResponse`, `409 SESSION_FINISHED` lifecycle, and Draft 2020-12 schema contract in [api_contract.json](shared/api_contract.json).

---

## Repository Structure

```text
E-Commerce-Agent/
├── agent/                       # Stdlib-only competition agent
│   ├── agent.py                 # start(), observe(), finish(), get_state_snapshot()
│   ├── catalogue_index.py       # Loads non-product filter taxonomy from vocab_snapshot.json
│   ├── vocab_snapshot.json      # Offline-generated category/brand/colour/size vocabularies
│   ├── confidence.py            # EV confidence scorer & 5-guard commit gate
│   ├── config.py                # Threshold constants (COMMIT_THRESHOLD=0.94, MAX_SEARCHES=4)
│   ├── extractor.py             # Pure-prefix Hinglish/English slot, negation & price parser
│   ├── filters.py               # Versioned FilterState, exclusions & positive signatures
│   ├── rezolve_client.py        # Stdlib Rezolve Labs Knowledge & Product Discovery client
│   ├── search_controller.py     # Budget reservation, relaxation ladder & Rezolve router
│   └── tests/                   # 62 automated tests (core, compliance, Rezolve HTTP, parity, OOD)
├── api/                         # FastAPI REST & WebSocket server
├── frontend/                    # React 19 + TypeScript + Vite 3-zone interactive UI
├── scripts/                     # build_vocab.py, setup_rezolve_kb.py, probe_rezolve.py, eval_perturbations.py, build_external_eval.py
├── data/                        # tune.jsonl, holdout.jsonl, synthetic_heldout.jsonl, external_*.jsonl, dev_results.jsonl
├── shared/api_contract.json     # Auto-generated schema contract
├── evaluate.py / search.py      # Official harness & local reference search
└── run.sh / run.ps1 / run.bat   # Cross-platform demo launchers
```

---

## Round 1 Quickstart Commands

```bash
# 1. Run official benchmark & regenerate --log output
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data dev.jsonl --log data/dev_results.jsonl

# 2. Run holdout and 15-suite OOD/perturbation verification
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data data/holdout.jsonl
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/eval_perturbations.py --strict

# 3. Run unit, compliance & Rezolve tests (57 stdlib tests pass; 5 parity tests pass in .venv)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s agent/tests
.venv/bin/python -B -m unittest discover -s agent/tests

# 4. Provision & verify live Rezolve Labs KB (requires team key)
export REZOLVE_API_KEY="your-key"
python3 -B scripts/setup_rezolve_kb.py
export REZOLVE_KB_ID="returned-kb-id"
python3 -B scripts/probe_rezolve.py
```

See [HOW_TO_RUN.md](HOW_TO_RUN.md) and [ARCHITECTURE.md](ARCHITECTURE.md) for full backend/UI launch steps and architectural decisions.
