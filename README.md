# Anticipatory Commerce Agent — Challenge 1 (Round 1)

**AgentX: The Agentic Commerce Challenge (Techfest, IIT Bombay 2026–27)**  
*Sub-millisecond, Python standard-library streaming shopping agent with zero wrong commits.*

---

## Overview & Benchmark Results

Measured with `PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py` (standard library only inside `agent/`) and `scripts/eval_perturbations.py --strict`:

| Suite | N | Baseline Acc | Agent Acc | Wrong Commits | Earliness Share | Searches / Req | Latency (mean / p95) | Baseline Score | Agent Score |
|---|---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `dev.jsonl` | 300 | 0.527 | **1.000** | **0** | 3.7% (0.51w / 16.3% oracle) | **1.00** (0.00 wasted) | 0.18 / 0.47 ms/word | 20.0 | **42.2** |
| `data/tune.jsonl` | 200 | 0.510 | **1.000** | **0** | 3.8% | **1.00** | 0.18 / 0.42 ms/word | 19.1 | **42.3** |
| `data/holdout.jsonl` | 100 | 0.560 | **1.000** | **0** | 3.4% (0.48w / 15.4% oracle) | **1.00** (0.00 wasted) | 0.18 / 0.44 ms/word | 21.8 | **42.0** |
| `data/external_ionio.jsonl` | 180 | — | **1.000** | **0** | 0.1% | 1.03 | 0.20 ms/word | — | **40.0** |
| `data/external_esci.jsonl` | 100 | — | **1.000** | **0** | 0.0% | 1.08 | 0.18 ms/word | — | **39.8** |
| `data/synthetic_heldout.jsonl` | 120 | — | **1.000** | **0** | 1.4% | **1.00** | 0.18 ms/word | — | **40.8** |

All 9 deterministic label-preserving perturbation suites (`swapped_closures`, `stripped_punctuation`, `standalone_em_dashes`, `reordered_clauses`, `conversational_filler`, `material_negation`, `hindi_teens`, `price_format_variants`, `asr_noise`) pass at **1.000 accuracy**, **0 wrong commits**, and **1.000 slot accuracy** (`SCORE 41.5 – 42.7`).

### `dev.jsonl` Per-Tag Breakdown & Slot Accuracy

| Tag | N | Accuracy | Wrong | Earliness | Score |
|---|---:|:---:|:---:|:---:|:---:|
| `plain` | 177 | 1.000 | 0 | 4.2% | 42.5 |
| `code_mixed` | 25 | 1.000 | 0 | 3.3% | 42.0 |
| `correction` | 55 | 1.000 | 0 | 2.9% | 41.7 |
| `late_constraint` | 50 | 1.000 | 0 | 2.8% | 41.7 |

Last-word slot accuracy across all benchmark suites: **`1.000`** (`category`, `colour`, `size`, `brand`, `max_price`, `min_price`).

---

## Model Architecture & Streaming Pipeline

Because Challenge 1 penalizes a wrong early guess (**`-1.00`**) 2.5× more heavily than a right answer rewards (**`+0.40`**), the agent combines deterministic pure-prefix extraction in Python's standard library with an expected-value commit gate and reserved-budget catalogue lookup:

```text
  Shopper Word w_t (CLI / FastAPI REST / WebSocket)
         │
         ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ 1. IncrementalExtractor (agent/extractor.py) + vocab_snapshot.json  │
  │    • Expands tokens (em-dash —, 1000-2000, ₹1,500/-, Rs.1500/-, 95%)│
  │    • Preserves 1-based word_index provenance across pure prefix     │
  │    • Parses Hinglish/English prices, fractions, polarity & closures │
  │    • Handles coordinated negation ("not suede", "no Audora") & typos│
  └──────────────────────────────┬──────────────────────────────────────┘
                                 ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ 2. FilterState (agent/filters.py)                                   │
  │    • Structured slots (category, colour, size, brand, min/max price)│
  │    • Versioned multi-slot updates, correction cooldown (4 words)    │
  │    • Exclusions (excluded slots + excluded_tokens) & commit sig     │
  └──────────────────────────────┬──────────────────────────────────────┘
                                 ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ 3. SearchController (agent/search_controller.py) ──► tools.search() │
  │    • Observe gate: !cooldown, category set, >=2 explicit slots,     │
  │      has_closure, uncached sig, searches_used < observe_budget (3)  │
  │    • Filters catalogue hits through state.is_excluded(product)      │
  └──────────────────────────────┬──────────────────────────────────────┘
                                 │
          ┌──────────────────────┴──────────────────────┐
          ▼ (during observe())                          ▼ (on finish())
  ┌───────────────────────────────┐     ┌───────────────────────────────┐
  │ 4. ConfidenceEngine           │     │ 5. Finish Resolution          │
  │    (agent/confidence.py)      │     │    (Agent.finish())           │
  │  Commit early ONLY if ALL:    │     │  • Valid commit? Reuse w/ 0   │
  │  • result_count == 1          │     │    extra searches (kept_commit)│
  │  • !in_cooldown & has_closure │     │  • Else run reserved search   │
  │  • confidence >= 0.94         │     │  • 0 hits -> cached 7-step    │
  │  • not has_committed          │     │    relaxation ladder (max 8)  │
  └───────────────┬───────────────┘     └───────────────┬───────────────┘
                  └──────────────────┬──────────────────┘
                                     ▼
                     Final product_id + UI/API Snapshot
```

### Brief Pipeline Walkthrough

1. **Pure-Prefix Extraction ([extractor.py](agent/extractor.py), [vocab_snapshot.json](agent/vocab_snapshot.json)):** On every incoming word `w_t`, `IncrementalExtractor` re-parses the prefix deterministically (`0.18 ms/word` mean) using precomputed category/brand/colour/size vocabularies—never reading `catalogue.csv` at runtime. Punctuation boundaries, Hinglish teens/fractions, INR notations, size-category compatibility, and `'no'` self-corrections (`black, no, white`) vs. distant negations (`no Audora`) stay synced to true 1-based word indices.
2. **State & Exclusion Tracking ([filters.py](agent/filters.py)):** Active constraints live in `FilterState` with per-slot versioning, active 4-word correction cooldown after revision cues, and `excluded_tokens` regex filters so negated words never leak into positive keyword queries.
3. **Reserved-Budget Search ([search_controller.py](agent/search_controller.py)):** Speculative searches stay gated until at least two explicit slots, a valid `category`, cooldown clearance, and a structural closure cue are present, holding 1 search in reserve for `finish()`. All retrieval goes strictly through counted `tools.search()` calls over `catalogue.csv`.
4. **Expected-Value Commit & Relaxation ([confidence.py](agent/confidence.py), [agent.py](agent/agent.py)):** Early commits fire once when a search narrows uniquely to 1 item at confidence `>= 0.94`. At `finish()`, unchanged or safely compatible early commits return in `0` extra searches (`1.00` total); otherwise `finish()` executes the reserved lookup and, on empty results, walks a cached 7-step relaxation ladder so the agent never abstains.

---

## Core Architecture Highlights

1. **Zero-Penalty Commit Discipline ([confidence.py](agent/confidence.py), [search_controller.py](agent/search_controller.py)):**
   - Commits early during `observe()` only when `result_count == 1`, zero active 4-word correction cooldown, structural closure cue present, calibrated confidence `>= 0.94`, and `>= 2` explicit non-inferred slots exist. Commit confidence is preserved across trailing polite tokens (`"thanks"`).
   - `SearchController` reserves a final search for `finish()` (`observe_budget = max_searches - 1`), caches exact and 7-step fallback relaxation queries, and skips redundant `finish()` re-searches when newly excluded tokens already do not match the committed product.

2. **Pure-Prefix Hinglish & English Extractor ([extractor.py](agent/extractor.py), [filters.py](agent/filters.py), [catalogue_index.py](agent/catalogue_index.py)):**
   - Pure-prefix token normalization retaining 1-based `word_index` alignment, comma/em-dash clause boundaries, Romanized Hindi numbers/teens (`terah sau`) & fractions (`saadhe`, `dhai`), INR price formats (`₹1,500/-`, `Rs.1500/-`, `4 hazaar`, `1000-2000`), inverted bounds (`not less than`, `not exceeding`), safe `'no'` correction vs. negation disambiguation (`black, no, white` vs. `no Audora`), coordinated exclusions (`except black or red`, `not suede`), and category-consistent size validation.
   - Pre-built taxonomy vocabularies in [vocab_snapshot.json](agent/vocab_snapshot.json) ensure runtime `Agent` never opens `catalogue.csv`, verified by [test_compliance.py](agent/tests/test_compliance.py).

3. **Verified REST / WebSocket Parity & Live React UI ([api/main.py](api/main.py), [api/routes/agent.py](api/routes/agent.py), [frontend/](frontend/src/App.tsx)):**
   - `/agent/start`, `/agent/observe`, `/agent/finish`, and `/agent/stream` share thread-offloaded (`asyncio.to_thread`), per-session `asyncio.Lock`-protected execution backed solely by `Agent.get_state_snapshot()`, matching [api_contract.json](shared/api_contract.json).
   - The React 19 UI automatically connects to the live backend via `/health`, highlights superseded ghost words, renders the early-vs-finalized `CommitTimeline`, and logs step-by-step Decision Journey events.

---

## Repository Structure

```text
E-Commerce-Agent/
├── agent/                       # Python stdlib-only competition core
│   ├── agent.py                 # start(), observe(), finish(), get_state_snapshot()
│   ├── catalogue_index.py       # Loads non-product taxonomy sets from vocab_snapshot.json
│   ├── vocab_snapshot.json      # Offline-built category/brand/colour/size vocabularies
│   ├── confidence.py            # EV confidence scorer & 5-guard commit gate
│   ├── config.py                # Threshold constants (COMMIT_THRESHOLD=0.94, MAX_SEARCHES=4)
│   ├── extractor.py             # Pure-prefix Hinglish/English slot, negation & price parser
│   ├── filters.py               # Versioned FilterState, exclusions & commit signatures
│   ├── search_controller.py     # Budget reservation & cached 7-step relaxation ladder
│   └── tests/                   # 56 automated tests (unit, compliance, parity, adversarial, OOD)
├── api/                         # FastAPI REST & WebSocket server
├── frontend/                    # React 19 + TypeScript + Vite 3-zone demo interface
├── scripts/                     # build_vocab.py, eval_perturbations.py, build_external_eval.py, split_dev.py
├── data/                        # dev_results.jsonl, tune.jsonl, holdout.jsonl, external_*.jsonl, synthetic_heldout.jsonl
├── shared/api_contract.json     # Draft 2020-12 schema contract
├── evaluate.py / search.py      # Competition evaluator & local catalogue search
├── catalogue.csv / dev.jsonl    # Starter kit catalogue (1,074 rows) & dev split (300 requests)
└── run.sh / run.ps1 / run.bat   # Full-stack demo launchers
```

---

## Quickstart Commands

```bash
# 1. Official 300-request dev evaluation + generate Round 1 submission log
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data dev.jsonl --log data/dev_results.jsonl

# 2. Tune, holdout, and 15-suite OOD/perturbation verification (2,818 queries)
PYTHONDONTWRITEBYTECODE=1 python3 -B evaluate.py --agent agent/agent.py --data data/holdout.jsonl
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/eval_perturbations.py --strict

# 3. Run automated test suite (51 stdlib tests pass bare; 56/56 pass in .venv)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s agent/tests
.venv/bin/python -B -m unittest discover -s agent/tests

# 4. Launch live FastAPI backend (:8000) + React demo UI (:5173)
./run.sh
```

See [HOW_TO_RUN.md](HOW_TO_RUN.md) and [ARCHITECTURE.md](ARCHITECTURE.md) for setup details and system architecture.
