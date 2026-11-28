"""Anticipatory E-Commerce Agent with streaming extraction, calibrated commit gate,
and full API state snapshot support.
"""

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
    from agent.confidence import ConfidenceEngine
    from agent.config import COMMIT_THRESHOLD, FINISH_BUDGET, MAX_SEARCHES
    from agent.extractor import IncrementalExtractor
    from agent.search_controller import SearchController
except (ImportError, ModuleNotFoundError):
    from confidence import ConfidenceEngine
    from config import COMMIT_THRESHOLD, FINISH_BUDGET, MAX_SEARCHES
    from extractor import IncrementalExtractor
    from search_controller import SearchController


class Agent:
    """Streaming conversational shopping agent complying with evaluate.py Tools contract."""

    def __init__(
        self,
        tools,
        max_searches: int = MAX_SEARCHES,
        finish_budget: int = FINISH_BUDGET,
        commit_threshold: float = COMMIT_THRESHOLD,
        risk_mode: str = "standard",
    ):
        self.tools = tools
        self.max_searches = max_searches
        self.finish_budget = finish_budget
        self.risk_mode = risk_mode
        self.confidence_engine = ConfidenceEngine(commit_threshold=commit_threshold)

        self.request_id: Optional[str] = None
        self.extractor = IncrementalExtractor()
        self.search_ctrl = SearchController(
            self.tools,
            max_searches=self.max_searches,
            finish_budget=self.finish_budget,
        )
        self.word_index = 0
        self.has_committed = False
        self.committed_product_id: Optional[str] = None
        self.committed_product: Optional[Dict[str, Any]] = None
        self.final_product: Optional[Dict[str, Any]] = None
        self.commit_filters_snapshot: Optional[Dict[str, Any]] = None
        self.commit_signature_snapshot: Optional[Tuple] = None
        self.commit_positive_snapshot: Optional[Tuple] = None
        self.last_confidence: float = 0.0
        self.last_reason: str = "initialized"

    def start(self, request_id: str) -> None:
        """Start a new streaming request."""
        self.request_id = request_id
        self.extractor = IncrementalExtractor()
        self.search_ctrl = SearchController(
            self.tools,
            max_searches=self.max_searches,
            finish_budget=self.finish_budget,
        )
        self.word_index = 0
        self.has_committed = False
        self.committed_product_id = None
        self.committed_product = None
        self.final_product = None
        self.commit_filters_snapshot = None
        self.commit_signature_snapshot = None
        self.commit_positive_snapshot = None
        self.last_confidence = 0.0
        self.last_reason = "started"

    def _compute_state_confidence(
        self,
        results: List[Dict[str, Any]],
        has_closure: bool,
        in_cooldown: bool,
    ) -> float:
        state = self.extractor.state
        effective_count = len(results)
        if effective_count == 1 and not self.search_ctrl.last_unique_match:
            effective_count = 2
        margin = 0.0
        if len(results) >= 2:
            margin = float(results[0].get("score", 0)) - float(results[1].get("score", 0))
        return self.confidence_engine.compute_confidence(
            result_count=effective_count,
            top1_score_margin=margin,
            num_filters=state.num_filters(),
            has_category=state.category is not None,
            has_brand=state.brand is not None,
            has_size=state.size is not None,
            has_colour=state.colour is not None,
            has_price=(state.max_price is not None or state.min_price is not None),
            word_index=self.word_index,
            words_since_last_slot_change=self.extractor.words_since_last_slot_change,
            correction_seen=self.extractor.correction_seen,
            in_cooldown=in_cooldown,
            has_closure=has_closure,
            is_code_mixed=self.extractor.is_code_mixed,
        )

    def _estimate_listening_confidence(
        self,
        state,
        has_closure: bool,
        in_cooldown: bool,
    ) -> float:
        """Estimate progressive pre-search confidence strictly below commit_threshold."""
        nf = state.num_filters()
        conf = 0.16 + nf * 0.15 + (0.04 if state.category else 0.0) + (0.04 if has_closure else 0.0)
        conf = min(0.84, conf)
        if in_cooldown:
            conf = max(0.15, conf - 0.25)
        return round(conf, 4)

    def _commit_still_valid(self, state) -> bool:
        """Return True when an existing early commit remains consistent with current state."""
        if not (self.has_committed and self.committed_product_id):
            return False
        if state.get_commit_signature() == self.commit_signature_snapshot:
            return True
        if (
            self.committed_product is not None
            and state.get_positive_signature() == self.commit_positive_snapshot
            and not state.is_excluded(self.committed_product)
        ):
            return True
        return False

    def observe(self, word: str) -> Optional[Dict[str, Any]]:
        """Observe one more incoming word. Return structured filter state + optional commit."""
        self.word_index += 1
        state = self.extractor.process_word(word, self.word_index)
        has_closure = self.extractor.has_closure_cue()
        in_cooldown = self.extractor.is_in_cooldown(self.word_index)

        commit_id: Optional[str] = None
        commit_preserved = self._commit_still_valid(state) and not in_cooldown
        confidence = (
            self.last_confidence
            if commit_preserved
            else self._estimate_listening_confidence(state, has_closure, in_cooldown)
        )
        reason = "observing"

        if in_cooldown:
            reason = "cooldown"
        elif self.search_ctrl.should_search(state, has_closure, in_cooldown):
            residual = self.extractor.get_residual_query()
            results = self.search_ctrl.search(state, residual)

            if results:
                confidence = self._compute_state_confidence(results, has_closure, in_cooldown)
                effective_count = 1 if (len(results) == 1 and self.search_ctrl.last_unique_match) else max(2, len(results))

                if self.confidence_engine.should_commit(
                    confidence=confidence,
                    result_count=effective_count,
                    in_cooldown=in_cooldown,
                    has_committed=self.has_committed,
                    has_closure=has_closure,
                ):
                    self.has_committed = True
                    self.committed_product_id = results[0]["product_id"]
                    self.committed_product = dict(results[0])
                    self.commit_filters_snapshot = dict(state.get_search_filters())
                    self.commit_signature_snapshot = state.get_commit_signature()
                    self.commit_positive_snapshot = state.get_positive_signature()
                    commit_id = self.committed_product_id
                    reason = "committed"
                else:
                    reason = "searched_ambiguous" if len(results) > 1 else "searched_held"
            else:
                confidence = 0.0
                reason = "searched_empty"
        elif self.has_committed:
            reason = "already_committed"

        self.last_confidence = confidence
        self.last_reason = reason

        out: Dict[str, Any] = {
            "filters": state.get_search_filters(),
            "confidence": confidence,
        }
        if commit_id:
            out["commit"] = commit_id
        return out

    def finish(self) -> Optional[str]:
        """Finalize request and return the best product_id without unnecessary searches or abstention."""
        self.extractor.flush()
        state = self.extractor.state

        if self._commit_still_valid(state):
            self.last_confidence = max(self.last_confidence, float(self.confidence_engine.commit_threshold))
            self.final_product = self.committed_product
            self.last_reason = "kept_commit"
            return self.committed_product_id

        residual = self.extractor.get_residual_query()
        results = self.search_ctrl.search(state, residual)
        if results:
            self.final_product = dict(results[0])
            search_conf = self._compute_state_confidence(results, has_closure=True, in_cooldown=False)
            slot_floor = min(0.89, self._estimate_listening_confidence(state, has_closure=True, in_cooldown=False) + 0.08)
            self.last_confidence = max(self.last_confidence, search_conf, slot_floor)
            self.last_reason = "finish_exact"
            return results[0]["product_id"]

        relaxed_results = self.search_ctrl.search_with_relaxation(state, residual)
        if relaxed_results:
            self.final_product = dict(relaxed_results[0])
            self.last_confidence = self._compute_state_confidence(
                relaxed_results, has_closure=True, in_cooldown=False
            )
            self.last_reason = "finish_relaxed"
            return relaxed_results[0]["product_id"]

        self.last_reason = "finish_fallback"
        self.final_product = self.committed_product
        return self.committed_product_id

    def get_state_snapshot(self) -> Dict[str, Any]:
        """Return full API-compatible snapshot using only counted search results."""
        state = self.extractor.state
        filters_detail: Dict[str, Optional[Dict[str, Any]]] = {}
        for slot in ("category", "colour", "size", "brand", "max_price", "min_price"):
            fv = getattr(state, slot)
            if fv is None:
                filters_detail[slot] = None
            else:
                filters_detail[slot] = {
                    "value": fv.value,
                    "confidence": fv.confidence,
                    "word_index": fv.word_index,
                    "provenance": list(fv.provenance),
                }

        top_candidates = [dict(p) for p in self.search_ctrl.last_results[:5]]
        committed_product = dict(self.committed_product) if self.committed_product is not None else None
        if committed_product is None and self.committed_product_id:
            for p in self.search_ctrl.last_results:
                if p.get("product_id") == self.committed_product_id:
                    committed_product = dict(p)
                    break

        return {
            "request_id": self.request_id,
            "word_index": self.word_index,
            "filters_detail": filters_detail,
            "filters": state.get_search_filters(),
            "residual_tokens": list(state.residual_tokens),
            "excluded": {k: sorted(v) for k, v in state.excluded.items()},
            "excluded_tokens": sorted(state.excluded_tokens),
            "version": state.version,
            "confidence": self.last_confidence,
            "searches_used": int(getattr(self.tools, "searches", self.search_ctrl.searches_used)),
            "searches_remaining": max(0, self.max_searches - int(getattr(self.tools, "searches", self.search_ctrl.searches_used))),
            "commit": self.committed_product_id if self.has_committed else None,
            "committed_product": committed_product,
            "final_product": dict(self.final_product) if self.final_product is not None else None,
            "top_candidates": top_candidates,
            "reason": self.last_reason,
        }
