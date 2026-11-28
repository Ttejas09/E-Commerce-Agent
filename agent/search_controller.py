"""SearchController with reserved final budget, full relaxation caching, and Rezolve routing."""

import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

_AGENT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _AGENT_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_DIR))

try:
    from agent.catalogue_index import BRAND_CATEGORIES
    from agent.config import FINISH_BUDGET, MAX_SEARCHES, PRICE_AROUND_MARGIN
    from agent.filters import FilterState
    from agent.rezolve_client import RezolveClient, RezolveError
except (ImportError, ModuleNotFoundError):
    from catalogue_index import BRAND_CATEGORIES
    from config import FINISH_BUDGET, MAX_SEARCHES, PRICE_AROUND_MARGIN
    from filters import FilterState
    from rezolve_client import RezolveClient, RezolveError


class SearchController:
    """Executes cached catalogue searches via tools.search() and optional RezolveClient."""

    def __init__(
        self,
        tools,
        max_searches: int = MAX_SEARCHES,
        finish_budget: int = FINISH_BUDGET,
        rezolve_client: Optional[RezolveClient] = None,
        rezolve_mode: Optional[str] = None,
    ):
        self.tools = tools
        self.max_searches = max_searches
        self.observe_budget = max(1, max_searches - 1) if max_searches >= 2 else max_searches
        self.finish_budget = max(max_searches, finish_budget)
        self.rezolve_client = rezolve_client if rezolve_client is not None else RezolveClient.from_env()
        mode = (rezolve_mode or os.getenv("REZOLVE_MODE") or ("hybrid" if self.rezolve_client.enabled else "local")).strip().lower()
        self.rezolve_mode = mode if mode in ("local", "hybrid", "primary") else "local"

        self.searches_used = 0
        self.cache: Dict[Tuple, List[Dict[str, Any]]] = {}
        self.unique_cache: Dict[Tuple, bool] = {}
        self.last_search_signature: Optional[Tuple] = None
        self.last_results: List[Dict[str, Any]] = []
        self.last_unique_match: bool = True

    def should_search(self, state: FilterState, has_closure: bool = False, in_cooldown: bool = False) -> bool:
        """Gate speculative searches during streaming while reserving a final finish() search."""
        if self.searches_used >= self.observe_budget:
            return False
        if in_cooldown:
            return False
        if state.category is None:
            return False
        explicit_slots = sum(
            1
            for s in state._SLOTS
            if getattr(state, s) is not None
            and not str(getattr(state, s).provenance[0]).startswith("inferred_")
        )
        if explicit_slots >= 2 and state.num_filters() >= 2 and has_closure:
            sig = state.get_signature()
            if sig in self.cache:
                return False
            return True
        return False

    def _run_backend_search(
        self,
        query: str,
        filters: Dict[str, Any],
        k: int = 10,
        prefer_rezolve: bool = False,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Execute a counted search via Rezolve (when enabled & selected) with circuit-breaker local fallback."""
        use_rezolve = (
            self.rezolve_client.enabled
            and not self.rezolve_client.is_circuit_open()
            and (self.rezolve_mode == "primary" or (self.rezolve_mode == "hybrid" and prefer_rezolve))
        )
        if use_rezolve:
            try:
                res = self.rezolve_client.search(
                    query=query,
                    filters=filters,
                    limit=k,
                    tools=self.tools,
                )
                return res.hits, res.unique_match
            except RezolveError:
                # Fail open cleanly to local search if remote Rezolve request fails
                pass

        hits = self.tools.search(query=query, filters=filters, k=k)
        return hits, (len(hits) == 1)

    def _apply_exclusions(self, state: FilterState, hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if (state.excluded or state.excluded_tokens) and hits:
            return [p for p in hits if not state.is_excluded(p)]
        return hits

    def search(self, state: FilterState, residual_query: str = "") -> List[Dict[str, Any]]:
        """Execute exact cached search under current FilterState. Never returns stale hits on cache miss."""
        sig = state.get_signature()
        if sig in self.cache:
            self.last_search_signature = sig
            self.last_results = self.cache[sig]
            self.last_unique_match = self.unique_cache.get(sig, len(self.last_results) == 1)
            return self.last_results

        if self.searches_used >= self.max_searches:
            self.last_search_signature = sig
            self.last_unique_match = False
            self.last_results = []
            return []

        filters = state.get_search_filters()
        tools_before = getattr(self.tools, "searches", None)
        hits, backend_unique = self._run_backend_search(
            query=residual_query,
            filters=filters,
            k=10,
            prefer_rezolve=(state.category is None),
        )
        if tools_before is not None:
            delta = max(0, int(getattr(self.tools, "searches", tools_before)) - int(tools_before))
            self.searches_used += max(1, delta)
        else:
            self.searches_used += 1
        hits = self._apply_exclusions(state, hits)
        is_unique = (len(hits) == 1 and backend_unique)

        self.cache[sig] = hits
        self.unique_cache[sig] = is_unique
        self.last_search_signature = sig
        self.last_results = hits
        self.last_unique_match = is_unique
        return hits

    def search_with_relaxation(
        self, state: FilterState, residual_query: str = ""
    ) -> List[Dict[str, Any]]:
        """Cached relaxation ladder when exact search returns 0 results at finish()."""
        filters = state.get_search_filters()
        exc_key = (
            tuple(sorted((k, tuple(sorted(v))) for k, v in state.excluded.items())),
            tuple(sorted(state.excluded_tokens)),
        )
        step_cache: Dict[Tuple, List[Dict[str, Any]]] = {}

        def _exec_search(q: str, f: dict, prefer_rezolve: bool = False) -> List[Dict[str, Any]]:
            cache_k = (q, tuple(sorted(f.items())), exc_key)
            if cache_k in step_cache:
                return step_cache[cache_k]
            if self.searches_used >= self.finish_budget:
                return []
            tools_before = getattr(self.tools, "searches", None)
            raw_hits, _ = self._run_backend_search(
                query=q,
                filters=f,
                k=10,
                prefer_rezolve=prefer_rezolve,
            )
            if tools_before is not None:
                delta = max(0, int(getattr(self.tools, "searches", tools_before)) - int(tools_before))
                self.searches_used += max(1, delta)
            else:
                self.searches_used += 1
            filtered = self._apply_exclusions(state, raw_hits)
            step_cache[cache_k] = filtered
            if filtered:
                self.last_results = filtered
            return filtered

        # Check catalogue brand-category compatibility first
        b = str(filters.get("brand", "")).lower()
        c = str(filters.get("category", "")).lower()
        if b and c and b in BRAND_CATEGORIES and c not in BRAND_CATEGORIES[b]:
            f_no_b = dict(filters)
            f_no_b.pop("brand", None)
            hits = _exec_search(residual_query, f_no_b)
            if hits:
                return hits

        # Step 1: Drop residual query
        if residual_query and filters:
            hits = _exec_search("", filters)
            if hits:
                return hits

        # Step 2: Relax price constraints (+15% max_price, -15% min_price)
        if "max_price" in filters or "min_price" in filters:
            relaxed = dict(filters)
            if "max_price" in filters:
                relaxed["max_price"] = int(relaxed["max_price"] * (1.0 + PRICE_AROUND_MARGIN))
            if "min_price" in filters:
                relaxed["min_price"] = int(relaxed["min_price"] * (1.0 - PRICE_AROUND_MARGIN))
            hits = _exec_search("", relaxed)
            if hits:
                return hits

        # Step 3: Drop brand
        if "brand" in filters:
            f3 = dict(filters)
            f3.pop("brand", None)
            hits = _exec_search("", f3)
            if hits:
                return hits

        # Step 4: Drop colour
        if "colour" in filters:
            f4 = dict(filters)
            f4.pop("brand", None)
            f4.pop("colour", None)
            hits = _exec_search("", f4)
            if hits:
                return hits

        # Step 5: Keep only category + size
        if "category" in filters:
            f5 = {"category": filters["category"]}
            if "size" in filters:
                f5["size"] = filters["size"]
            hits = _exec_search("", f5)
            if hits:
                return hits

        # Step 6: Category + residual query
        if "category" in filters:
            hits = _exec_search(residual_query, {"category": filters["category"]})
            if hits:
                return hits

        # Step 7: Semantic / unconstrained fallback so finish() never abstains when candidates exist
        if residual_query:
            hits = _exec_search(residual_query, {}, prefer_rezolve=True)
            if hits:
                return hits

        hits = _exec_search("", {})
        if hits:
            return hits

        return self.last_results
