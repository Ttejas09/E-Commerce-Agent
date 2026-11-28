"""Structured FilterState representation with correction history, exclusions, and versioning."""

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Set, Tuple, Union


@dataclass
class FilterValue:
    """Single resolved slot value with provenance metadata."""

    value: Union[str, int]
    confidence: float
    word_index: int
    provenance: List[str]
    source_lang: str = "en"
    superseded_by: Optional["FilterValue"] = None


@dataclass
class FilterState:
    """Mutable structured query state tracked incrementally over streaming words."""

    category: Optional[FilterValue] = None
    colour: Optional[FilterValue] = None
    size: Optional[FilterValue] = None
    brand: Optional[FilterValue] = None
    max_price: Optional[FilterValue] = None
    min_price: Optional[FilterValue] = None
    excluded: Dict[str, Set[str]] = field(default_factory=dict)
    excluded_tokens: Set[str] = field(default_factory=set)
    residual_tokens: List[str] = field(default_factory=list)
    informative_modifiers: Set[str] = field(default_factory=set)
    version: int = 0
    last_correction_word: Optional[int] = None

    _SLOTS: Tuple[str, ...] = ("category", "colour", "size", "brand", "max_price", "min_price")

    def get_search_filters(self) -> dict:
        """Return a dict of non-None filter slot values."""
        result: dict = {}
        for slot in self._SLOTS:
            fv: Optional[FilterValue] = getattr(self, slot)
            if fv is not None:
                result[slot] = fv.value
        return result

    def get_signature(self) -> tuple:
        """Hashable signature over active slots, exclusions, and informative modifiers."""
        def _val(slot: str):
            fv: Optional[FilterValue] = getattr(self, slot)
            return fv.value if fv is not None else None

        exc_sig = tuple(sorted((k, tuple(sorted(v))) for k, v in self.excluded.items()))
        return (
            _val("category"),
            _val("colour"),
            _val("size"),
            _val("brand"),
            _val("max_price"),
            _val("min_price"),
            exc_sig,
            tuple(sorted(self.excluded_tokens)),
            tuple(sorted(self.informative_modifiers)),
        )

    def get_commit_signature(self) -> tuple:
        """Signature used by finish() to decide whether an early commit stays valid."""
        return self.get_signature()

    def get_positive_signature(self) -> tuple:
        """Signature over positive slots and informative modifiers (excluding negative constraints)."""
        def _val(slot: str):
            fv: Optional[FilterValue] = getattr(self, slot)
            return fv.value if fv is not None else None

        return (
            _val("category"),
            _val("colour"),
            _val("size"),
            _val("brand"),
            _val("max_price"),
            _val("min_price"),
            tuple(sorted(self.informative_modifiers)),
        )

    def clear_exclusions(self) -> None:
        """Reset negative constraints before rebuilding from the full prefix."""
        self.excluded.clear()
        self.excluded_tokens.clear()

    def exclude_filter(self, slot: str, value: str) -> None:
        """Add an excluded structured attribute value (e.g. 'not black', 'except jeans')."""
        if slot not in self.excluded:
            self.excluded[slot] = set()
        self.excluded[slot].add(str(value).lower())

    def exclude_token(self, token: str) -> None:
        """Add an excluded descriptive/material keyword (e.g. 'not suede', 'no leather')."""
        clean = str(token).strip().lower()
        if clean:
            self.excluded_tokens.add(clean)

    def is_excluded(self, product: dict) -> bool:
        """Return True if product violates any structured or token-level exclusion."""
        for slot, exc_vals in self.excluded.items():
            prod_val = str(product.get(slot, "")).lower()
            if prod_val and prod_val in exc_vals:
                return True
        if self.excluded_tokens:
            haystack = f"{product.get('title', '')} {product.get('description', '')}".lower()
            for tok in self.excluded_tokens:
                if re.search(rf"\b{re.escape(tok)}\b", haystack):
                    return True
        return False

    def num_filters(self) -> int:
        """Count non-None structured filter slots."""
        return sum(1 for slot in self._SLOTS if getattr(self, slot) is not None)

    def set_filter(
        self,
        slot: str,
        value: Union[str, int],
        confidence: float,
        word_index: int,
        provenance: List[str],
        source_lang: str = "en",
    ) -> None:
        """Set a filter slot, tracking multi-slot corrections and compound expansions accurately."""
        existing: Optional[FilterValue] = getattr(self, slot, None)
        new_fv = FilterValue(
            value=value,
            confidence=confidence,
            word_index=word_index,
            provenance=provenance,
            source_lang=source_lang,
        )

        if existing is not None:
            # Same starting word index (e.g. "navy" -> "navy blue") is phrase refinement, not correction.
            is_correction = (existing.value != value and word_index != existing.word_index)
            if is_correction:
                existing.superseded_by = new_fv
                self.version += 1
                self.last_correction_word = word_index

        setattr(self, slot, new_fv)

    def clear_filter(self, slot: str, word_index: Optional[int] = None) -> bool:
        """Clear a filter slot when invalidated or removed; returns True if it changed."""
        existing: Optional[FilterValue] = getattr(self, slot, None)
        if existing is None:
            return False
        setattr(self, slot, None)
        self.version += 1
        if word_index is not None:
            self.last_correction_word = word_index
        return True
