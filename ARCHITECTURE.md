# Architectural Decision Records (ADR)
## Anticipatory Commerce Agent — Rezolve AI × Techfest IIT Bombay (PS1)

**Version:** 2.3  
**Date:** 2026-11-27  
**Status:** Approved & Implemented  
**Authors:** Team Tejas (Core Engine, Backend & UI)

---

## Executive Summary & Scorecard

The Anticipatory Commerce Agent predicts shopper intent, infers structured product filters (`category`, `colour`, `size`, `brand`, `max_price`, `min_price`) plus material/style descriptors, and commits to target products as early as safely possible during streaming text/speech input.

| Metric | Starter Baseline | Achieved (`dev.jsonl`, public) |
|---|---|---|
| **Accuracy** | 52.7% | **100.0%** (300/300) |
| **Wrong Commits** | 0 | **0** |
| **Earliness Share** | 0.0% | **6.1%** (0.84 words early; oracle max 16.3%) |
| **Searches / Request** | 1.53 | **1.37** (wasted 0.37) |
| **Latency** | — | **0.25 ms/word** (**0.65 ms/word p95**) |
| **Composite Score** | 20.0 | **42.9** |

> **Note on earliness:** Using closure cues plus stability-gated triggering (`is_phrase_stable(1)` + `MID_PHRASE_OPENERS` guard) and unique-score margin detection, the agent commits safely on most unique requests with **0 wrong commits**. See ADR 002 for expected-value safety analysis.

---

## Architecture Overview

```
                      Streaming Spoken Words / Text
                                   │
                                   ▼
             ┌───────────────────────────────────────────┐
             │         Incremental Extractor             │
             │  - Multi-word sliding window (n=1..3)     │
             │  - Style/material modifier preservation   │
             │  - Safe Levenshtein (dist <= 1, len >= 5) │
             │  - Hinglish, fractions & negations        │
             │  - Catalogue grounding & mutual inference │
             │  - Correction cooldown & stability guard  │
             └─────────────────────┬─────────────────────┘
                                   │ FilterState (versioned)
                                   ▼
             ┌───────────────────────────────────────────┐
             │            Search Controller              │
             │  - Query signature cache                  │
             │  - Closure / stability search gate (>=3)  │
             │  - 6-step catalogue relaxation ladder     │
             │  - Immediate brand-conflict resolution    │
             └─────────────────────┬─────────────────────┘
                                   │ Candidates & Score Margin
                                   ▼
             ┌───────────────────────────────────────────┐
             │             Confidence Engine             │
             │  - Expected value (EV) risk gate          │
             │  - Unique result or top1_score_margin >=1 │
             │  - Zero active correction cooldown        │
             │  - Structural closure OR stable non-opener│
             └─────────────────────┬─────────────────────┘
                                   │
                    ┌──────────────┴──────────────┐
                    ▼                             ▼
           Confidence >= 0.94            Confidence < 0.94
             {"commit": PID}                   None
```

---

## ADR 001: Standard-Library-Only In-Loop Execution & Zero LLMs in Word Loop

### Context
Problem Statement 1 evaluates latency per streaming word with a hard limit of $p95 < 10\text{ ms/word}$. The official evaluation harness (`evaluate.py`) explicitly mandates Python 3.9+ standard library only with zero external packages.

### Decision
* The core agent (`agent/`) must rely strictly on standard Python libraries (`re`, `csv`, `math`, `typing`, `dataclasses`, `sys`, `pathlib`).
* **Zero external LLM or agentic frameworks** (e.g., LangChain, CrewAI, AutoGen, OpenAI/Gemini API calls) are permitted inside the streaming word-by-word loop.
* All extraction, matching, normalization, and confidence gating are implemented with deterministic, catalogue-grounded streaming algorithms.

### Consequences
* **Latency:** Sub-millisecond streaming (**0.25 ms/word mean, 0.65 ms/word p95** — well under the $10\text{ ms}$ cap).
* **Determinism:** 100% reproducible results with zero API rate limits, costs, or network failure modes.
* **Compliance:** 100% compliant with the submission instructions and `evaluate.py`.

---

## ADR 002: Mathematical Optimization of the Scoring Function & Zero Wrong Commits

### Context
The evaluation scoring function per request is defined as:
$$\text{Score} = 100 \times \Big( 0.40 \times \mathbb{I}(\text{correct}) + 0.60 \times \text{earliness\_share} - 1.0 \times \text{wrong\_commits} - 0.02 \times \max(0, \text{searches} - 1) \Big)$$

### Mathematical Derivation
* A correct commit yields at most $+0.40 + 0.60 \times (\text{earliness}) \approx +0.45\text{ to }+0.52$.
* A wrong commit incurs an immediate penalty of $-1.0$ and forces a final correction, resulting in a net $-1.0$ to $-0.60$ hit that wipes out the score of $2\text{--}3$ successful requests.
* **Expected Value Breakeven:**
  $$\mathbb{E}[\Delta \text{Score}] = P(\text{correct}) \times (0.60 \times \text{earliness}) - (1 - P(\text{correct})) \times 1.0 > 0$$
  For an average earliness share of $15\%$:
  $$P(\text{correct}) \times (0.09) - (1 - P(\text{correct})) \times 1.0 > 0 \implies P(\text{correct}) > \frac{1}{1.09} \approx 91.7\%$$

### Decision
1. **Commit Threshold:** Set to $0.94$.
2. **Commit Safety Invariants:** An early commit is **strictly forbidden** unless all 4 conditions hold simultaneously:
   - Unambiguously unique winner: either **1 product** matches (`len(hits) == 1`) OR top-ranked product has a strict keyword/score lead (`top1_score_margin >= 1.0`).
   - Correction cooldown is expired (`words_since_correction >= 4`).
   - Either a structural closure cue (`has_closure`) OR stability across non-opener trailing context (`is_phrase_stable(1)`, excluding `MID_PHRASE_OPENERS`, recently consumed tokens, and terminal periods).
   - Commit-once discipline (`not has_committed`).

### Consequences
* **Zero wrong commits** across all 300 public development requests.
* **Earliness increased from 3.7% to 6.1%** (0.84 words early) and composite score rose from baseline **20.0** to **42.9**.

---

## ADR 003: Catalogue Grounding & Mutual Inference

### Context
Shoppers frequently omit explicit category names (e.g., *"Sonquil blue around 7k for my sister"* or *"Urbanyx in blue 32 waist max 2000"*). Standard keyword search fails when the category filter is empty.

### Decision
Pre-compute static catalogue knowledge graphs in [agent/catalogue_index.py](file:///d:/E-Commerce-Agent/agent/catalogue_index.py):
1. **Brand-to-Category Exclusivity (`BRAND_CATEGORIES`):**
   - Brands like `Sonquil` and `Audora` *only* manufacture `headphones`.
   - `Tikkra` and `Horavo` *only* manufacture `watches`.
   - `Packwise` *only* manufactures `backpacks`.
   - When a brand with an exclusive category is detected, the agent **automatically infers and locks the category slot**.
2. **Size-to-Category Exclusivity (`CATEGORY_SIZES`):**
   - Waist sizes (`28`, `30`, `32`, `34`, `36`, `38`) in the catalogue occur exclusively in `jeans`.
   - When waist size notation or a waist measurement is observed, the agent **automatically infers `category = "jeans"`**.

### Consequences
* Fully solves requests with missing category words without requiring extra searches or hallucinations.
* Verified by adversarial tests `adv-price-2` and `adv-waist-1`.

---

## ADR 004: Conflict-Aware Search Controller & 6-Step Relaxation Ladder

### Context
When user requests contain conflicting constraints (e.g., *"Loomsy kurta"*, where Loomsy does not make kurtas in the catalogue), standard search returns 0 hits. Naive relaxation ladders relax price or query keywords first, exhausting their search budget before addressing the actual conflict.

### Decision
Implement an intelligent 6-step relaxation ladder in [agent/search_controller.py](file:///d:/E-Commerce-Agent/agent/search_controller.py):
0. **Brand-Category Conflict Check:** If `(brand, category)` is impossible according to `BRAND_CATEGORIES`, **immediately drop `brand`**.
1. **Step 1 (Drop residual query):** Re-run exact structured filters without residual keywords.
2. **Step 2 (Price relaxation):** Expand `max_price` by $+15\%$ (`PRICE_AROUND_MARGIN = 0.15`) and drop `min_price` if set.
3. **Step 3 (Drop brand):** Relax brand constraint while keeping category, colour, size, and price.
4. **Step 4 (Drop colour):** Drop `brand` and `colour`.
5. **Step 5 (Category + size):** Keep only `category` and optional `size`.
6. **Step 6 (Category fallback):** Fallback to `category` with `residual_query`.

### Budget Management
* During streaming word observation: Max 1 search per unique filter signature, capped at `MAX_SEARCHES = 4` (reserving the 4th search slot for `finish()` on stability-gated searches).
* At `finish()`: If an early commit is confirmed with unchanged filters, returns cached commit immediately (`0` extra searches); otherwise searches exact filters or relaxes up to `finish_budget = 8` if needed.

### Consequences
* Streaming searches average **1.37 per request** (`0.37` wasted) while cutting end-of-request uncertainty and unlocking early commits on non-closure phrasing.

---

## ADR 005: Streaming Extractor, Normalization & Typo Tolerance

### Context
Spoken and text queries contain typos, Hinglish loanwords, Romanized Hindi numbers, fractional budget notations, and multi-word phrases.

### Decision
Implement streaming incremental extraction in [agent/extractor.py](file:///d:/E-Commerce-Agent/agent/extractor.py):
1. **Token Buffer & Multi-Word Lookahead:**
   - 3-token window handles compound categories (`running shoes`, `track pants`, `t shirts`) and compound brands (`Kesar Loom`).
2. **Safe Levenshtein Distance $\le 1$:**
   - Applied only when `len(token) >= 5` (`FUZZY_MIN_LEN`) to prevent short false positives (e.g., prevents `red` $\leftrightarrow$ `bed`).
   - Recovers typos like `strydoo` $\rightarrow$ `Strydo`, `sneekers` $\rightarrow$ `sneakers`, `sandels` $\rightarrow$ `sandals`.
3. **Hinglish & Romanized Hindi Support:**
   - Normalized numbers (`ek` $\rightarrow 1$, `do` $\rightarrow 2$, `aath` $\rightarrow 8$, `das` $\rightarrow 10$).
   - Hindi fractions (`dedh hazaar` $\rightarrow 1500$, `dhai hazaar` $\rightarrow 2500$).
   - Budget postpositions (`2000 tak` $\rightarrow \text{max\_price}=2000$).
   - Colours (`safed`, `kaala`, `neela`, `laal`, `gulabi`).

---

## ADR 006: Speech-to-Text (STT) & Real-Time Voice Streaming

### Context
The starter kit outlines live audio streaming as a stretch goal. Audio models on the server would degrade per-word latency.

### Decision
Adopt a **Two-Tier Speech Architecture**:
1. **Frontend Client-Side ASR:**
   - Person B's frontend uses the Web Speech API (`webkitSpeechRecognition`) with `continuous: true` and `interimResults: true`.
   - Transcription occurs on-device with zero server latency.
2. **WebSocket Streaming (`ws://localhost:8000/agent/stream`):**
   - Transcribed words are pushed over an open WebSocket connection as lightweight JSON frames.
   - Eliminates HTTP handshake latency.
   - Server streams back filter chips, top 3 candidate products, and confidence in real time.

---

## ADR 007: Two-Agent Division of Labor & Frozen Schema Contract

### Context
Development is split between Person A (Backend & Core Agent) and Person B (Frontend UI). Person B must not be blocked by backend implementation details.

### Decision
1. **Contract Freeze:**
   - Exported formal Draft 2020-12 JSON Schema to [shared/api_contract.json](file:///d:/E-Commerce-Agent/shared/api_contract.json).
   - Pydantic v2 schemas pinned in [api/schemas.py](file:///d:/E-Commerce-Agent/api/schemas.py).
2. **Stateful Session Management:**
   - Implemented [api/session_manager.py](file:///d:/E-Commerce-Agent/api/session_manager.py) with 10-minute TTL and per-session concurrency locking (`asyncio.Lock`).
3. **Product Lookup:**
   - Pre-indexed all 1,074 catalogue items into memory for $O(1)$ lookups at `GET /products/{product_id}`.

---

## ADR 008: Audio-First Robustness & Negative Constraint Routing

### Context
Real-world voice interactions introduce acoustic homophones (`"ate"` for `8`, `"for"` for `4`), Hinglish negation patterns (`"nahi"` for corrections vs `"not black"` for exclusions), and vocabulary shifts.

### Decision
1. **Acoustic Homophone Normalization:**
   - Map numbers frequently transcribed homophonically by Web Speech ASR (`ate` $\rightarrow$ `8`, `too`/`to` $\rightarrow$ `2`) when appearing adjacent to size cues.
2. **Negative Constraint Filtering:**
   - Detect negation prepositions (`not`, `dont`, `except`, `without`) and route the negated value into `state.excluded` rather than active slots.
   - Filter search results post-retrieval against `state.excluded` to prevent negative attributes from appearing.
3. **Correction Signal Disambiguation:**
   - Separate conversational negation markers like `"nahi"` into `CORRECTION_SIGNALS` so they trigger slot supersession rather than false negative exclusion.

---

## ADR 009: React 19 State Synchronization & Non-Exact Short Human Query Hardening

### Context
In real UI user testing, human inputs such as `"Sneaker under 3000"` or `"shoes under 2000"` yielded no results or blank candidate cards:
1. **React 19 Asynchronous State Queue:** In React 19, `setState(updater)` inside async promise loops does not execute synchronously. The hook pattern `let currentState = null; setState(s => { currentState = s; return s; })` resulted in `currentState` remaining permanently `null`, immediately aborting every word transmission and leaving the UI frozen on `"No pick yet"`.
2. **Residual Query Pollution:** Price prepositions (`under`, `below`), digits (`3000`), and singular category tokens leaked into `residual_tokens`, skewing search ranking.
3. **Speculative Gate Starvation:** Strict 3-filter gating prevented `top_candidates` from showing candidate cards during observation of short 2-slot queries.
4. **Vague Hypernyms:** Words like `"shoes"`, `"shoe"`, `"footwear"`, and `"pants"` lacked direct category mapping.

### Decision
1. **Ref-Based Synchronous State Machine & Sequence Guards:**
   - In `frontend/src/hooks/useAgent.ts`, manage synchronous `stateRef`, `sessionSeqRef`, and `pendingStartRef` across HTTP requests and replay loops, eliminating stale closures and out-of-order races.
2. **Hypernym Normalization & Material Preservation:**
   - Map colloquial footwear hypernyms (`shoes`, `shoe`, `footwear` $\rightarrow$ `sneakers`) and bottom wear (`pants`, `pant` $\rightarrow$ `track pants`), while preserving `STYLE_OR_MATERIAL_MODIFIERS` (`denim`, `corduroy`, `canvas`) in `residual_tokens` rather than premature category assignment (`denims` stays `jeans`).
3. **Residual Query Hygiene:**
   - Track exact consumed token spans and strip price operators (`under`, `below`, `budget`, `upto`, `around`), digits, size indicators, and known filter keywords from `get_residual_query()`.
4. **Compliant Candidate Previews & Decision Journey:**
   - `api/routes/agent.py` strictly surfaces `top_candidates` from `session.agent.search_ctrl.last_results[:5]` (never bypassing `Tools.search()`). The UI renders live candidate narrowing, honest early-commit vs end-of-request timelines, runner-up candidates, and the step-by-step `"How It Picked & Finalized"` trace.

---

## ADR 010: Standalone ML Prototype Suite (Tests Only — Not in Scored or API Path)

### Context
The scored competition agent (`agent/agent.py`) uses a hand-tuned additive confidence formula
and standard-library keyword matching. It does **not** import any ML models.

An offline 3-model Micro-ML prototype suite under `agent/models/` was also trained and validated by unit tests (`agent/tests/test_models.py`), kept decoupled from `agent/agent.py` and `api/routes/agent.py`.

### Decision
The offline suite under `agent/models/` provides:

1. **Model 1: Dense Semantic Retrieval** — 128-d LSA prototype retrieval evaluated in `test_models.py`.
2. **Model 2: BIO Sequence Slot Tagger** — Token-level slot classification prototype tested in `test_models.py`.
3. **Model 3: Calibrated Commit Gate** — ML commit probability prototype tested in `test_models.py`.

### Competition Fallback Guarantee
If `scikit-learn` / `numpy` are not installed, `model_registry.py` falls back gracefully to deterministic rules.
Neither `agent/agent.py` nor `api/routes/agent.py` imports or calls these models.

---

## Verification & Out-of-Distribution Validation

The system is validated by an automated test suite of **40** unit, OOD, v2 improvements, ML models, and adversarial tests ([agent/tests/](agent/tests/)):
- `test_models.py`: Model 1 dense semantic retrieval, Model 2 BIO slot tagger, Model 3 calibrated commit confidence, and microsecond CPU latency checks.
- `test_v2_improvements.py`: Material/style modifier preservation (`denim jacket`, `corduroy cap`), directional prices (`above`, `not more than`, `between`), non-closure & unique-score early commits, hypernyms, speech homophones, negative constraints, and bug-fix regressions.
- `test_adversarial.py`: 15 complex query patterns (negative constraints, double/triple corrections, conversational filler, non-standard word order, budget intervals, phonetic typos, Hindi phrasing).
- `test_ood_generalization.py`: 7 tests covering unseen categories, colours, and synthetic external datasets.
- `test_extractor.py`, `test_hinglish.py`, `test_corrections.py`, `test_confidence.py`, `test_integration.py`.

```bash
python -m unittest discover -s agent/tests
# Ran 40 tests - OK
```
