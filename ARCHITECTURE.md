# Architecture — Anticipatory Commerce Agent (Round 1)

**Status:** Round 1 Freeze-Ready (`consolidated-all`)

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
│ • RezolveClient router (hybrid default / primary / loc)│
│ • Synced tools.search() / tools.record_search(1) audit │
└─────────────────────────┬──────────────────────────────┘
                          │ hits + unique_match (!hasMore)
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

## Verified Round 1 Scorecard

| Suite | N | Acc | Wrong | Earliness | Searches/Req | Mean / p95 ms | Score |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dev.jsonl` | 300 | **1.000** | **0** | 3.7% (0.51w / 16.3% oracle) | **1.00** | 0.17 / 0.41 | **42.2** |
| `data/tune.jsonl` | 200 | **1.000** | **0** | 3.8% | **1.00** | 0.17 / 0.42 | **42.3** |
| `data/holdout.jsonl` | 100 | **1.000** | **0** | 3.4% (0.48w / 15.4% oracle) | **1.00** | 0.18 / 0.44 | **42.0** |
| `data/external_ionio.jsonl` | 180 | **1.000** | **0** | 0.1% | 1.03 | 0.21 | **40.0** |
| `data/external_esci.jsonl` | 100 | **1.000** | **0** | 0.0% | 1.08 | 0.15 | **39.8** |
| `data/synthetic_heldout.jsonl` | 120 | **1.000** | **0** | 1.4% | **1.00** | 0.18 | **40.8** |
| 9 Perturbation Suites | 53–300 | **1.000** | **0** | 2.5–4.5% | 1.00–1.05 | 0.16–0.26 | **41.5–42.7** |

---

## Architectural Decisions (Round 1)

### 1. Python Standard-Library Core & Zero Uncounted Catalogue Lookups
- Runtime modules under `agent/` import strictly from Python's standard library, verified by [agent/tests/test_compliance.py](agent/tests/test_compliance.py).
- Non-product taxonomy vocabularies (`categories`, `brands`, `colours`, `category_sizes`) are pre-built offline into [agent/vocab_snapshot.json](agent/vocab_snapshot.json) by [scripts/build_vocab.py](scripts/build_vocab.py). At runtime, `Agent` never opens `catalogue.csv` or any JSONL dataset and routes every search through `tools.search()` or `tools.record_search(1)`.

### 2. Zero-Wrong-Commit EV Policy & Closure Gate
- Because `evaluate.py` applies a `-1.00` wrong-commit penalty against `+0.40` accuracy reward, `ConfidenceEngine.should_commit()` commits only when `confidence >= 0.94`, `result_count == 1` (`not hasMore`), zero active 4-word cooldown, closure cue detected, and `>= 2` explicit non-inferred slots exist.
- Periods (`.`) and question marks (`?`) do not trigger early commits (53 mid-sentence boundaries precede self-corrections in `dev.jsonl`), and trailing post-commit tokens preserve commit confidence (`>= 0.94`).

### 3. Pure-Prefix Extractor & State Integrity
- `IncrementalExtractor.process_word()` expands compound tokens (em-dash boundaries, `1000-2000`, `1k-2k`, `₹1,500/-`, `Rs.1500/-`) while stamping original 1-based word indices, guards `FUZZY_MIN_LEN = 5` with `NO_FUZZY_WORDS` + `"top rated"` filters, validates sizes against `CATEGORY_SIZES[category]`, supports Hindi teens `11–19` / spoken fractions / bounded price polarity switches (`not less than`, `not exceeding`), and enforces distance/verb guards on `'no'` so late brand negations (`no Audora`) exclude cleanly.
- `FilterState.set_filter()` tracks multi-slot overwrites (`existing.word_index != word_index`) independently across slots.

### 4. Reserved Search Budget & 7-Step Cached Relaxation
- `SearchController` caps streaming lookups at `observe_budget = max_searches - 1`, never returns stale `last_results` on cache misses, caches relaxation ladder steps through unconstrained fallback so `finish()` never abstains, and skips redundant `finish()` re-searches when positive state matches or newly added exclusions already do not match `committed_product`.

### 5. Rezolve Labs Integration (`RezolveClient`)
- [agent/rezolve_client.py](agent/rezolve_client.py) provides Managed Knowledge Retrieval ingestion (`create_knowledge_base`, `upload_document`, `wait_until_ready`), Semantic Product Search (`price_lte`/`price_gte`, `hitCount == 1 and not hasMore`), persistent keep-alive HTTP/1.1 connection reuse with zero phantom credits on idle socket reconnects, circuit-breaker failover to `tools.search()`, and synced `searches_used` accounting.
- Configured via `REZOLVE_API_KEY`, `REZOLVE_KB_ID`, and `REZOLVE_MODE` (`hybrid` default when enabled; `primary` selectable after verifying [scripts/probe_rezolve.py](scripts/probe_rezolve.py)).

### 6. Unified FastAPI REST/WebSocket Backend
- [api/main.py](api/main.py) and [api/routes/agent.py](api/routes/agent.py) serve `/agent/start`, `/agent/observe`, `/agent/finish`, WebSocket `/agent/stream`, root `/products/{product_id}`, and `/health` from shared thread-offloaded (`asyncio.to_thread`) helpers backed solely by `Agent.get_state_snapshot()`, returning `409 SESSION_FINISHED` for completed sessions until TTL cleanup and flat `ErrorResponse` JSON matching [shared/api_contract.json](shared/api_contract.json).
