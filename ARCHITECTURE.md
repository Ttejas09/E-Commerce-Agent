# Architecture — Anticipatory Commerce Agent (Round 1)

---

## System Architecture

```text
Streaming Speech / Text Words (w_1 ... w_T)
                 │
                 ▼
┌────────────────────────────────────────────────────────┐
│ IncrementalExtractor (agent/extractor.py)              │
│ • Pure-prefix normalization & 1-based word_index sync  │
│ • Hinglish/English numbers, fractions, currency formats│
│ • Multi-word & guarded fuzzy matching (FUZZY_MIN_LEN=5)│
│ • Coordinated attribute & material negation            │
│ • Correction signal tracking & closure detection       │
└─────────────────────────┬──────────────────────────────┘
                          │ FilterState + signature
                          ▼
┌────────────────────────────────────────────────────────┐
│ SearchController (agent/search_controller.py)          │
│ • Reserved final search (observe_budget = max - 1)     │
│ • Cached exact lookup + 7-step relaxation ladder       │
│ • Exclusive counted lookup via tools.search()          │
└─────────────────────────┬──────────────────────────────┘
                          │ hits (result_count == 1)
                          ▼
┌────────────────────────────────────────────────────────┐
│ ConfidenceEngine (agent/confidence.py)                 │
│ • Commit gate: count == 1, !cooldown, closure, >=0.94  │
└──────────────┬─────────────────────────┬───────────────┘
               ▼                         ▼
         Commit Early             Wait until finish()
   (preserves confidence;       (re-verifies iff positive state
    zero wasted re-search)       or matching exclusion changes)
```

---

## Verified Benchmark Summary

| Suite | N | Acc | Wrong | Earliness | Searches/Req | Mean / p95 ms | Score |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dev.jsonl` | 300 | **1.000** | **0** | 3.7% (0.51w / 16.3% oracle) | **1.00** | 0.18 / 0.47 | **42.2** |
| `data/tune.jsonl` | 200 | **1.000** | **0** | 3.8% | **1.00** | 0.18 / 0.42 | **42.3** |
| `data/holdout.jsonl` | 100 | **1.000** | **0** | 3.4% (0.48w / 15.4% oracle) | **1.00** | 0.18 / 0.44 | **42.0** |
| `data/external_ionio.jsonl` | 180 | **1.000** | **0** | 0.1% | 1.03 | 0.20 | **40.0** |
| `data/external_esci.jsonl` | 100 | **1.000** | **0** | 0.0% | 1.08 | 0.18 | **39.8** |
| `data/synthetic_heldout.jsonl` | 120 | **1.000** | **0** | 1.4% | **1.00** | 0.18 | **40.8** |
| 9 Perturbation Suites | 53–300 | **1.000** | **0** | 2.5–4.5% | 1.00–1.05 | 0.17–0.22 | **41.5–42.7** |

---

## Core Design Decisions

### 1. Python Standard-Library Core & Zero Uncounted Catalogue Lookups
- Runtime modules under `agent/` import strictly from Python's standard library, verified by AST inspection in [test_compliance.py](agent/tests/test_compliance.py).
- Non-product taxonomy vocabularies (`categories`, `brands`, `colours`, `category_sizes`, exclusive brand/size priors) are extracted offline into [vocab_snapshot.json](agent/vocab_snapshot.json) by [build_vocab.py](scripts/build_vocab.py). At runtime, `Agent` never opens `catalogue.csv` or any dataset file, routing every product lookup through `tools.search()`.

### 2. Zero-Wrong-Commit EV Policy & Closure Gate
- Because `evaluate.py` penalizes a wrong early commit by `-1.00` against a `+0.40` accuracy reward, `ConfidenceEngine.should_commit()` commits only when confidence `>= 0.94`, `result_count == 1`, no 4-word correction cooldown is active, a closure cue is present, and `>= 2` explicit non-inferred slots exist.
- Periods (`.`) and question marks (`?`) do not trigger early commits cleanly preventing mid-utterance false triggers before corrections, and commit confidence persists across trailing polite tokens.

### 3. Pure-Prefix Extractor & State Integrity
- `IncrementalExtractor.process_word()` expands compound tokens (`—`, `1000-2000`, `1k-2k`, `₹1,500/-`, `Rs.1500/-`, `95%`) while stamping 1-based word indices, guards `FUZZY_MIN_LEN = 5` with `NO_FUZZY_WORDS` + `"top rated"` filters, validates sizes against `CATEGORY_SIZES[category]`, resolves Hinglish teens/fractions and inverted price bounds (`not less than`, `not exceeding`), and enforces distance/verb guards on `'no'` so late brand negations (`no Audora`) exclude properly.
- `FilterState.set_filter()` tracks multi-slot overwrites (`existing.word_index != word_index`) independently across slots.

### 4. Reserved Search Budget & 7-Step Cached Relaxation
- `SearchController` caps streaming lookups at `observe_budget = max_searches - 1`, never returns stale `last_results` on budget misses, caches relaxation ladder steps through unconstrained fallback so `finish()` always returns a candidate, and skips redundant `finish()` re-searches when positive slots match or newly excluded tokens do not match `committed_product`.

### 5. Unified FastAPI REST/WebSocket Backend & React 19 UI
- [api/main.py](api/main.py) and [api/routes/agent.py](api/routes/agent.py) serve `/agent/start`, `/agent/observe`, `/agent/finish`, WebSocket `/agent/stream`, root `/products/{product_id}`, and `/health` from shared thread-offloaded (`asyncio.to_thread`) helpers backed solely by `Agent.get_state_snapshot()`, returning `409 SESSION_FINISHED` after completion until TTL cleanup and flat `ErrorResponse` JSON matching [shared/api_contract.json](shared/api_contract.json).
- [App.tsx](frontend/src/App.tsx), [CommitTimeline.tsx](frontend/src/components/CommitTimeline.tsx), and [ThePickStack.tsx](frontend/src/components/ThePickStack.tsx) automatically connect to the live backend via `/health`, display superseded ghost chips, and track the full Decision Journey step log.
