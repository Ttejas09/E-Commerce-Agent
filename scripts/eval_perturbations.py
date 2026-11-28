"""Phase 0 Multi-Dataset & Label-Preserving Perturbation Evaluation Harness.

Provides:
1. Reproducible generator for data/synthetic_heldout.jsonl (120 rows, 5 families x 24).
2. Nine deterministic (seed=42) label-preserving perturbations of dev.jsonl.
3. Unified evaluation runner using evaluate.run & evaluate.summarise across:
   - dev.jsonl, data/tune.jsonl, data/holdout.jsonl
   - data/external_ionio.jsonl, data/external_esci.jsonl
   - data/synthetic_heldout.jsonl
   - All 9 perturbation suites
   Reporting Accuracy, Wrong Commits, Earliness, Searches/Req, Latency, Score,
   plus max_price and min_price slot accuracy.

Run with:
    PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/eval_perturbations.py --strict
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import copy
import json
from pathlib import Path
import random
import re
import statistics
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import evaluate  # noqa: E402
import search  # noqa: E402
from agent.agent import Agent  # noqa: E402


SIZELESS_CATEGORIES = {"backpacks", "caps", "headphones", "wallets", "watches"}

HINDI_COLOUR_WORDS = {
    "black": "kaala",
    "white": "safed",
    "brown": "bhura",
    "blue": "neela",
    "red": "laal",
    "green": "hara",
    "yellow": "peela",
    "pink": "gulabi",
}

HINDI_TEEN_PRICES = [
    (1100, "gyarah sau"),
    (1200, "baarah sau"),
    (1300, "terah sau"),
    (1400, "chaudah sau"),
    (1500, "pandrah sau"),
    (1600, "solah sau"),
    (1700, "satrah sau"),
    (1800, "atharah sau"),
    (1900, "unnis sau"),
]

DEV_CLOSURES = [
    "for a wedding",
    "if you have it",
    "this week",
    "for my dad",
    "for my brother",
    "as a gift",
    "nothing too flashy",
    "for the gym",
    "for office",
    "chahiye please",
    "hai kya?",
    "dikhao na",
    "milega?",
    "please",
    "thanks",
]

OOD_CLOSURES = [
    "for a college fest",
    "before Friday",
    "for Diwali",
    "whenever available",
    "in stock right now",
]

DEV_OPENINGS_RE = re.compile(
    r"^(?:hey,\s*do you have any|hi,\s*i want|i'm looking for|i'd like|"
    r"can you find me|do you have|looking for|show me|get me|i need|"
    r"kya aapke paas|bhaiya,\s*dikhao|mere liye|mujhe|ek)\s+",
    re.IGNORECASE,
)

KNOWN_MATERIALS = [
    "suede", "denim", "cotton", "fleece", "quilted", "bomber",
    "leather", "puffer", "corduroy", "linen", "silk", "analog", "digital", "wireless",
]

CATEGORY_SINGULAR = {
    "running shoes": "running shoes",
    "sneakers": "sneakers",
    "sandals": "sandals",
    "t-shirts": "t-shirt",
    "shirts": "shirt",
    "jeans": "jeans",
    "track pants": "track pants",
    "hoodies": "hoodie",
    "jackets": "jacket",
    "dresses": "dress",
    "kurtas": "kurta",
    "backpacks": "backpack",
    "caps": "cap",
    "wallets": "wallet",
    "watches": "watch",
    "headphones": "headphones",
}


def load_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_catalogue_by_id() -> dict[str, dict]:
    return {p["product_id"]: p for p in search.load_catalogue()}


def _find_phrase_end(words: list[str], phrase_tokens: list[str]) -> int | None:
    if not phrase_tokens:
        return None
    cleaned = [re.sub(r"^[^\w₹]+|[^\w₹]+$", "", w.lower()) for w in words]
    stripped_price = [re.sub(r"(?:₹|/|-rupees|,-?)$", "", c.lstrip("₹")).replace(",", "") for c in cleaned]
    p_low = [re.sub(r"^[^\w₹]+|[^\w₹]+$", "", p.lower()) for p in phrase_tokens]
    plen = len(p_low)
    for start in range(len(cleaned) - plen, -1, -1):
        if cleaned[start : start + plen] == p_low:
            return start + plen
    if plen == 1:
        target = re.sub(r"(?:₹|/|-rupees)$", "", p_low[0].lstrip("₹")).replace(",", "")
        if target and (len(target) >= 3 or target.isdigit()):
            for idx in range(len(cleaned) - 1, -1, -1):
                if cleaned[idx] == target or stripped_price[idx] == target:
                    return idx + 1
    return None


def _matches_exclusions(
    prod: dict,
    expected_excluded: dict[str, list[str]] | None = None,
    expected_excluded_tokens: list[str] | None = None,
) -> bool:
    if expected_excluded:
        for slot, vals in expected_excluded.items():
            if str(prod.get(slot, "")).lower() in {v.lower() for v in vals}:
                return False
    if expected_excluded_tokens:
        hay = (prod["title"] + " " + prod["description"]).lower()
        for tok in expected_excluded_tokens:
            if re.search(rf"\b{re.escape(tok.lower())}\b", hay):
                return False
    return True


def _compute_honest_earliest(
    words: list[str],
    active_filters: dict,
    slot_end_idx: dict[str, int],
    target: str,
    min_t: int = 1,
    expected_excluded: dict[str, list[str]] | None = None,
    expected_excluded_tokens: list[str] | None = None,
    exc_end_idx: int | None = None,
) -> int:
    for t in range(max(1, min_t), len(words) + 1):
        settled = {
            s: val
            for s, val in active_filters.items()
            if s in slot_end_idx and slot_end_idx[s] <= t
        }
        if not settled:
            continue
        use_exc = expected_excluded if (exc_end_idx is None or exc_end_idx <= t) else None
        use_tok = expected_excluded_tokens if (exc_end_idx is None or exc_end_idx <= t) else None
        hits = [
            p for p in search.search("", settled, k=200)
            if _matches_exclusions(p, use_exc, use_tok)
        ]
        if len(hits) == 1 and hits[0]["product_id"] == target:
            return t
    return len(words)


# ---------------------------------------------------------------------------
# Held-out Synthetic Dataset Generator (5 families x 24 rows = 120 rows)
# ---------------------------------------------------------------------------

def generate_synthetic_heldout(seed: int = 42) -> list[dict]:
    """Deterministically generate 120 realistic/OOD held-out rows from catalogue.csv."""
    rng = random.Random(seed)
    catalogue = search.load_catalogue()

    # Helper to verify uniqueness
    def is_unique(flt: dict, target_id: str, exc_map=None, exc_toks=None) -> bool:
        hits = [
            p for p in search.search("", flt, k=200)
            if _matches_exclusions(p, exc_map, exc_toks)
        ]
        return len(hits) == 1 and hits[0]["product_id"] == target_id

    rows: list[dict] = []
    next_id = 1

    def make_row(
        text: str,
        flt: dict,
        slot_end_idx: dict[str, int],
        target: str,
        tags: list[str],
        min_t: int = 1,
        expected_excluded: dict[str, list[str]] | None = None,
        expected_excluded_tokens: list[str] | None = None,
        exc_end_idx: int | None = None,
    ) -> dict:
        nonlocal next_id
        text = re.sub(r"\s+", " ", text).strip()
        words = text.split()
        active = {k: v for k, v in flt.items() if v is not None}
        assert is_unique(active, target, expected_excluded, expected_excluded_tokens), (text, active, target)
        earliest = _compute_honest_earliest(
            words, active, slot_end_idx, target,
            min_t=min_t,
            expected_excluded=expected_excluded,
            expected_excluded_tokens=expected_excluded_tokens,
            exc_end_idx=exc_end_idx,
        )
        row = {
            "id": f"heldout-{next_id:04d}",
            "text": text,
            "words": words,
            "filters": {
                "category": flt.get("category"),
                "colour": flt.get("colour"),
                "size": flt.get("size"),
                "brand": flt.get("brand"),
                "max_price": flt.get("max_price"),
                "min_price": flt.get("min_price"),
            },
            "target": target,
            "earliest": earliest,
            "tags": tags,
        }
        if expected_excluded:
            row["expected_excluded"] = expected_excluded
        if expected_excluded_tokens:
            row["expected_excluded_tokens"] = expected_excluded_tokens
        next_id += 1
        return row

    # --- Family 1: Unseen phrasing, size-first & unseen closures (24 rows) ---
    uniq_ccsb: list[dict] = []
    by_ccsb: dict[tuple, list[dict]] = defaultdict(list)
    for p in catalogue:
        by_ccsb[(p["category"], p["colour"], p["size"], p["brand"])].append(p)
    for k, grp in sorted(by_ccsb.items()):
        if len(grp) == 1:
            uniq_ccsb.append(grp[0])

    # Ensure all 16 categories represented in Family 1
    by_cat_f1: dict[str, list[dict]] = defaultdict(list)
    for p in uniq_ccsb:
        by_cat_f1[p["category"]].append(p)
    f1_picks: list[dict] = []
    for cat in sorted(by_cat_f1):
        rng.shuffle(by_cat_f1[cat])
        f1_picks.append(by_cat_f1[cat][0])
    remaining_f1 = [p for cat in sorted(by_cat_f1) for p in by_cat_f1[cat][1:]]
    rng.shuffle(remaining_f1)
    f1_picks.extend(remaining_f1[: 24 - len(f1_picks)])

    f1_openings = [
        "Need to pick up",
        "Searching for",
        "Could you pull up",
        "Shop for",
        "Anyone stock",
    ]
    f1_closures = [
        "before Friday",
        "for a college fest",
        "in stock right now",
        "for monsoon travel",
        "whenever available",
        "",
    ]
    for idx, p in enumerate(f1_picks):
        cat_word = CATEGORY_SINGULAR[p["category"]]
        col = p["colour"]
        brand = p["brand"]
        sz = p["size"]
        closure = f1_closures[idx % len(f1_closures)]
        flt = {
            "category": p["category"],
            "colour": col,
            "size": sz or None,
            "brand": brand,
        }
        if idx % 3 == 0 and sz:
            # Size-first phrasing
            core = f"Size {sz} {col} {brand} {cat_word}"
            tags = ["size_first"]
        else:
            op = f1_openings[idx % len(f1_openings)]
            if sz:
                core = f"{op} {brand} {col} {cat_word} size {sz}"
            else:
                core = f"{op} {col} {cat_word} by {brand}"
            tags = []
        text = f"{core} {closure}".strip()
        words = text.split()
        end_idx = {
            "category": _find_phrase_end(words, cat_word.split()),
            "colour": _find_phrase_end(words, col.split()),
            "brand": _find_phrase_end(words, brand.split()),
        }
        if sz:
            end_idx["size"] = _find_phrase_end(words, [sz])
        rows.append(make_row(text, flt, end_idx, p["product_id"], tags))

    # --- Family 2: min_price, ranges & <200 floors (24 rows) ---
    price_groups: list[tuple[dict, dict, int | None, int | None, bool]] = []
    # Find (cat, col, size, brand) groups with distinct prices
    for key, grp in sorted(by_ccsb.items()):
        if len(grp) >= 2:
            prices = [x["price"] for x in grp]
            if len(set(prices)) != len(prices):
                continue
            grp_sorted = sorted(grp, key=lambda x: x["price"])
            # Upper/lower extreme or bracket
            hi_p = grp_sorted[-1]
            prev_p = grp_sorted[-2]["price"]
            lo_val = ((prev_p // 100) + 1) * 100
            if prev_p < lo_val <= hi_p["price"]:
                price_groups.append((hi_p, grp_sorted[-2], lo_val, None, False))
            # Cheapest with <200 floor + max_price
            low_p = grp_sorted[0]
            next_p = grp_sorted[1]["price"]
            hi_val = ((low_p["price"] + 99) // 100) * 100
            if low_p["price"] <= hi_val < next_p:
                price_groups.append((low_p, grp_sorted[1], 199, hi_val, True))
            # Middle bracket if >= 3
            if len(grp_sorted) >= 3:
                mid_p = grp_sorted[1]
                lo_b = ((grp_sorted[0]["price"] // 50) + 1) * 50
                hi_b = (mid_p["price"] // 50) * 50 + 50
                if grp_sorted[0]["price"] < lo_b <= mid_p["price"] <= hi_b < grp_sorted[2]["price"]:
                    price_groups.append((mid_p, grp_sorted[0], lo_b, hi_b, False))

    rng.shuffle(price_groups)
    # Pick 4 with <200 floor, 12 pure min_price (ensuring wallets coverage), 8 range [min_price, max_price]
    floor200 = [x for x in price_groups if x[4]][:4]
    all_pure_min = [x for x in price_groups if not x[4] and x[3] is None]
    wallet_min = [x for x in all_pure_min if x[0]["category"] == "wallets"][:1]
    other_min = [x for x in all_pure_min if x not in wallet_min]
    pure_min = wallet_min + other_min[: 12 - len(wallet_min)]
    ranged = [x for x in price_groups if not x[4] and x[3] is not None][:8]
    f2_picks = floor200 + pure_min + ranged

    min_templates = [
        "not less than {lo}",
        "no less than {lo}",
        "at least {lo}",
        "{lo} se upar",
    ]
    for idx, (p, _other, lo_v, hi_v, is_floor) in enumerate(f2_picks):
        cat_word = CATEGORY_SINGULAR[p["category"]]
        col = p["colour"]
        brand = p["brand"]
        sz = p["size"]
        sz_part = f"size {sz} " if sz else ""
        op = f1_openings[idx % len(f1_openings)]
        if is_floor:
            price_str = f"starting from ₹199 under ₹{hi_v}/-"
        elif hi_v is not None:
            price_str = f"between {lo_v} and {hi_v}"
        else:
            tmpl = min_templates[idx % len(min_templates)]
            price_str = tmpl.format(lo=lo_v)
        text = f"{op} {brand} {col} {cat_word} {sz_part}{price_str}".strip()
        flt = {
            "category": p["category"],
            "colour": col,
            "size": sz or None,
            "brand": brand,
            "min_price": lo_v,
            "max_price": hi_v,
        }
        words = text.split()
        end_idx = {
            "category": _find_phrase_end(words, cat_word.split()),
            "colour": _find_phrase_end(words, col.split()),
            "brand": _find_phrase_end(words, brand.split()),
            "min_price": _find_phrase_end(words, [str(lo_v)]) or _find_phrase_end(words, [f"₹{lo_v}"]),
        }
        if sz:
            end_idx["size"] = _find_phrase_end(words, [sz])
        if hi_v is not None:
            end_idx["max_price"] = _find_phrase_end(words, [str(hi_v)]) or _find_phrase_end(words, [f"₹{hi_v}/-"])
        rows.append(make_row(text, flt, end_idx, p["product_id"], ["min_price"]))

    # --- Family 3: Multi-slot corrections & standalone " — " em-dashes (24 rows) ---
    # 16 multi-slot sized/general + 8 category-switch size invalidation (into sizeless category)
    sized_uniq = [p for p in uniq_ccsb if p["size"]]
    sizeless_uniq = [p for p in uniq_ccsb if not p["size"]]
    rng.shuffle(sized_uniq)
    rng.shuffle(sizeless_uniq)

    f3_targets = sized_uniq[:16] + sizeless_uniq[:8]
    for idx, p in enumerate(f3_targets):
        cat_word = CATEGORY_SINGULAR[p["category"]]
        col = p["colour"]
        brand = p["brand"]
        sz = p["size"]

        # Pick distinctly different old attributes
        old_col = "black" if col != "black" else "white"
        old_cat = "sneakers" if p["category"] != "sneakers" else "jackets"
        old_cat_w = CATEGORY_SINGULAR[old_cat]
        old_sz = "9" if old_cat == "sneakers" else "L"
        if old_sz == sz:
            old_sz = "8" if old_cat == "sneakers" else "M"
        old_brand = "Pacevo" if brand != "Pacevo" else "Strydo"

        if idx < 16:
            # Multi-slot correction with standalone " — "
            if idx % 2 == 0:
                prefix = f"Need to pick up {old_col} {old_cat_w} size {old_sz} — scratch that,"
                suffix = f"{col} {cat_word} size {sz} by {brand} before Friday"
            else:
                prefix = f"Searching for {old_brand} {old_col} {old_cat_w} size {old_sz} — wait, make it"
                suffix = f"{brand} {col} {cat_word} size {sz}"
            text = f"{prefix} {suffix}"
            flt = {"category": p["category"], "colour": col, "size": sz, "brand": brand}
        else:
            # Category-switch size invalidation: old sized -> new sizeless
            prefix = f"Could you pull up {old_col} {old_cat_w} size {old_sz} — make it"
            suffix = f"{col} {cat_word} by {brand}"
            text = f"{prefix} {suffix}"
            flt = {"category": p["category"], "colour": col, "size": None, "brand": brand}

        words = text.split()
        # Only count new phrase indices AFTER the em-dash correction!
        dash_pos = words.index("—") + 1  # 1-based position of "—"
        suffix_words = words[dash_pos:]
        end_idx = {
            "category": dash_pos + _find_phrase_end(suffix_words, cat_word.split()),
            "colour": dash_pos + _find_phrase_end(suffix_words, col.split()),
            "brand": dash_pos + _find_phrase_end(suffix_words, brand.split()),
        }
        if flt["size"]:
            end_idx["size"] = dash_pos + _find_phrase_end(suffix_words, [sz])
        rows.append(make_row(text, flt, end_idx, p["product_id"], ["correction", "multi_slot"], min_t=dash_pos + 1))

    # --- Family 4: Hinglish OOD + Hindi teens 11–19 + digit/float+scale (24 rows) ---
    # Price patterns: all 9 Hindi teens 11-19 + digit/float+scale
    f4_price_specs = HINDI_TEEN_PRICES + [
        (4000, "4 hazaar"),
        (2500, "2.5 thousand"),
        (1500, "15 sau"),
        (3500, "saadhe teen hazaar"),
    ]
    hinglish_openings = [
        "Yaar koi",
        "Bhai dekhna zara",
        "Apne paas",
        "Dukaan pe",
    ]
    hinglish_closures = [
        "mil jayega kya",
        "dikhao yaar",
        "jaldi batao",
        "",
    ]

    # Collect products with Hindi-mapped colours that are unique at (cat, col, sz, brand) and price <= max_p
    f4_candidates: list[tuple[dict, int, str]] = []
    used_f4_pids: set[str] = set()
    for idx in range(24):
        max_p, p_phrase = f4_price_specs[idx % len(f4_price_specs)]
        cands = [
            p for p in uniq_ccsb
            if p["colour"] in HINDI_COLOUR_WORDS
            and p["price"] <= max_p
            and p["product_id"] not in used_f4_pids
        ]
        # Fallback if exact price has no unique product (pick one unique with max_p)
        if not cands:
            cands = [
                p for p in uniq_ccsb
                if p["colour"] in HINDI_COLOUR_WORDS and p["price"] <= max_p
            ]
        rng.shuffle(cands)
        chosen = cands[0]
        used_f4_pids.add(chosen["product_id"])
        f4_candidates.append((chosen, max_p, p_phrase))

    for idx, (p, max_p, p_phrase) in enumerate(f4_candidates):
        op = hinglish_openings[idx % len(hinglish_openings)]
        cl = hinglish_closures[idx % len(hinglish_closures)]
        h_col = HINDI_COLOUR_WORDS[p["colour"]]
        cat_word = CATEGORY_SINGULAR[p["category"]]
        brand = p["brand"]
        sz = p["size"]
        sz_part = f"size {sz} " if sz else ""
        text = f"{op} {brand} {h_col} {cat_word} {sz_part}{p_phrase} tak {cl}".strip()
        flt = {
            "category": p["category"],
            "colour": p["colour"],
            "size": sz or None,
            "brand": brand,
            "max_price": max_p,
        }
        words = text.split()
        end_idx = {
            "category": _find_phrase_end(words, cat_word.split()),
            "colour": _find_phrase_end(words, [h_col]),
            "brand": _find_phrase_end(words, brand.split()),
            "max_price": _find_phrase_end(words, p_phrase.split()),
        }
        if sz:
            end_idx["size"] = _find_phrase_end(words, [sz])
        rows.append(make_row(text, flt, end_idx, p["product_id"], ["code_mixed"]))

    # --- Family 5: Colour & material negations (24 rows: 12 colour + 12 material) ---
    # 5A: 12 colour-exclusion rows from (category, size, brand) groups with 2 or 3 colours
    by_csb: dict[tuple, list[dict]] = defaultdict(list)
    for p in catalogue:
        by_csb[(p["category"], p["size"], p["brand"])].append(p)
    col_excl_cands: list[tuple[dict, list[str]]] = []
    for key, grp in sorted(by_csb.items()):
        cols = sorted({x["colour"] for x in grp})
        if len(grp) == 2 and len(cols) == 2:
            col_excl_cands.append((grp[0], [c for c in cols if c != grp[0]["colour"]]))
        elif len(grp) == 3 and len(cols) == 3:
            col_excl_cands.append((grp[0], [c for c in cols if c != grp[0]["colour"]]))
    rng.shuffle(col_excl_cands)

    for idx, (p, exc_cols) in enumerate(col_excl_cands[:12]):
        cat_word = CATEGORY_SINGULAR[p["category"]]
        brand = p["brand"]
        sz = p["size"]
        sz_part = f"size {sz} " if sz else ""
        op = f1_openings[idx % len(f1_openings)]
        if len(exc_cols) == 1:
            exc_phrase = f"not {exc_cols[0]}"
        elif idx % 2 == 0:
            exc_phrase = f"except {exc_cols[0]} or {exc_cols[1]}"
        else:
            exc_phrase = f"neither {exc_cols[0]} nor {exc_cols[1]}"
        text = f"{op} {cat_word} by {brand} {sz_part}{exc_phrase}".strip()
        flt = {
            "category": p["category"],
            "colour": None,
            "size": sz or None,
            "brand": brand,
        }
        words = text.split()
        end_idx = {
            "category": _find_phrase_end(words, cat_word.split()),
            "brand": _find_phrase_end(words, brand.split()),
        }
        if sz:
            end_idx["size"] = _find_phrase_end(words, [sz])
        exc_end = _find_phrase_end(words, exc_phrase.split())
        rows.append(
            make_row(
                text, flt, end_idx, p["product_id"], ["negation"],
                expected_excluded={"colour": exc_cols},
                exc_end_idx=exc_end,
            )
        )

    # 5B: 12 material-exclusion rows from (cat, col, size, brand) groups differing by material
    mat_excl_cands: list[tuple[dict, str]] = []
    for key, grp in sorted(by_ccsb.items()):
        if len(grp) != 2:
            continue
        p0, p1 = grp[0], grp[1]
        h0 = (p0["title"] + " " + p0["description"]).lower()
        h1 = (p1["title"] + " " + p1["description"]).lower()
        for mat in KNOWN_MATERIALS:
            in0 = bool(re.search(rf"\b{mat}\b", h0))
            in1 = bool(re.search(rf"\b{mat}\b", h1))
            if in0 != in1:
                target_p = p1 if in0 else p0
                mat_excl_cands.append((target_p, mat))
                break
    rng.shuffle(mat_excl_cands)

    for idx, (p, mat) in enumerate(mat_excl_cands[:12]):
        cat_word = CATEGORY_SINGULAR[p["category"]]
        col = p["colour"]
        brand = p["brand"]
        sz = p["size"]
        sz_part = f"size {sz} " if sz else ""
        op = f1_openings[idx % len(f1_openings)]
        text = f"{op} {brand} {col} {cat_word} {sz_part}not {mat}".strip()
        flt = {
            "category": p["category"],
            "colour": col,
            "size": sz or None,
            "brand": brand,
        }
        words = text.split()
        end_idx = {
            "category": _find_phrase_end(words, cat_word.split()),
            "colour": _find_phrase_end(words, col.split()),
            "brand": _find_phrase_end(words, brand.split()),
        }
        if sz:
            end_idx["size"] = _find_phrase_end(words, [sz])
        exc_end = _find_phrase_end(words, ["not", mat])
        rows.append(
            make_row(
                text, flt, end_idx, p["product_id"], ["negation"],
                expected_excluded_tokens=[mat],
                exc_end_idx=exc_end,
            )
        )

    assert len(rows) == 120, f"Expected 120 synthetic heldout rows, got {len(rows)}"
    return rows


# ---------------------------------------------------------------------------
# Nine Deterministic Label-Preserving Perturbations of dev.jsonl
# ---------------------------------------------------------------------------

def _clone_with_text(orig: dict, new_text: str, new_earliest: int, tag: str, extra: dict | None = None) -> dict:
    new_text = re.sub(r"\s+", " ", new_text).strip()
    new_words = new_text.split()
    out = {
        "id": f"{orig['id']}__{tag}",
        "text": new_text,
        "words": new_words,
        "filters": copy.deepcopy(orig["filters"]),
        "target": orig["target"],
        "earliest": max(1, min(new_earliest, len(new_words))),
        "tags": list(orig.get("tags", [])) + [f"pert_{tag}"],
    }
    if extra:
        out.update(extra)
    return out


def perturb_swapped_closures(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for r in dev_rows:
        t_low = r["text"].lower()
        matched = None
        for cl in sorted(DEV_CLOSURES, key=len, reverse=True):
            if t_low.endswith(cl):
                matched = cl
                break
        if matched is None:
            continue
        stem = r["text"][: len(r["text"]) - len(matched)].rstrip(" ,")
        new_cl = rng.choice(OOD_CLOSURES)
        new_text = f"{stem} {new_cl}"
        new_words = new_text.split()
        out.append(_clone_with_text(r, new_text, min(r["earliest"], len(new_words)), "swapped_closures"))
    return out


def perturb_stripped_punctuation(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    out = []
    for r in dev_rows:
        new_words = []
        changed = False
        for w in r["words"]:
            nw = re.sub(r"^[,.\?!]+|[,.\?!]+$", "", w)
            if not nw:
                nw = w
            if nw != w:
                changed = True
            new_words.append(nw)
        if not changed:
            continue
        new_text = " ".join(new_words)
        out.append(_clone_with_text(r, new_text, r["earliest"], "stripped_punctuation"))
    return out


def perturb_standalone_em_dashes(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    out = []
    for r in dev_rows:
        new_words = []
        shift = 0
        old_e = r["earliest"]
        changed = False
        for idx_1, w in enumerate(r["words"], 1):
            w_low = w.lower()
            # Preserve greeting comma on hey, / hi, / bhaiya,
            if idx_1 <= 2 and w_low in ("hi,", "hey,", "bhaiya,"):
                new_words.append(w)
                continue
            if w.endswith((",", ".")) and len(w) > 1 and not re.match(r"^\d+[\.,]\d+$", w):
                stem = w[:-1]
                new_words.append(stem)
                new_words.append("—")
                changed = True
                if idx_1 < old_e:
                    shift += 1
            else:
                new_words.append(w)
        if not changed:
            continue
        new_text = " ".join(new_words)
        out.append(_clone_with_text(r, new_text, old_e + shift, "standalone_em_dashes"))
    return out


def perturb_reordered_clauses(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for r in dev_rows:
        if r.get("tags"):
            continue
        text = r["text"]
        # Strip opening and closure
        m_op = DEV_OPENINGS_RE.match(text)
        op = m_op.group(0).strip() if m_op else ""
        body = text[m_op.end():] if m_op else text
        cl = ""
        for cand_cl in sorted(DEV_CLOSURES, key=len, reverse=True):
            if body.lower().endswith(cand_cl):
                cl = body[len(body) - len(cand_cl):]
                body = body[: len(body) - len(cand_cl)].rstrip(" ,")
                break
        clauses = [c.strip() for c in re.split(r",\s+", body) if c.strip()]
        if len(clauses) < 2:
            continue
        reordered = list(reversed(clauses))
        if reordered == clauses:
            continue
        new_body = ", ".join(reordered)
        new_text = " ".join(p for p in (op, new_body, cl) if p).strip()
        new_words = new_text.split()
        # Recompute honest earliest for reordered text using active filters
        active = {k: v for k, v in r["filters"].items() if v is not None}
        prod = catalogue_by_id[r["target"]]
        end_idx = {}
        col_syns = {
            "grey": [["grey"], ["gray"], ["charcoal"], ["dark", "grey"], ["light", "grey"], ["dark", "gray"], ["light", "gray"]],
            "navy": [["navy"], ["navy", "blue"], ["dark", "blue"], ["deep", "blue"], ["indigo"]],
            "olive": [["olive"], ["olive", "green"]],
            "blue": [["blue"], ["sky", "blue"], ["light", "blue"], ["teal"], ["cyan"]],
            "maroon": [["maroon"], ["burgundy"], ["wine"]],
            "beige": [["beige"], ["cream"]],
            "gold": [["gold"], ["golden"]],
            "white": [["white"], ["ivory"], ["off-white"], ["off", "white"]],
            "tan": [["tan"], ["khaki"]],
            "red": [["red"], ["crimson"]],
            "green": [["green"], ["emerald"], ["forest"], ["mint"]],
            "yellow": [["yellow"], ["mustard"], ["amber"]],
            "pink": [["pink"], ["rose"]],
            "brown": [["brown"], ["chocolate"], ["coffee"], ["camel"]],
        }
        size_syns = {
            "XS": [["xs"], ["extra", "small"]],
            "S": [["s"], ["small"]],
            "M": [["m"], ["medium"]],
            "L": [["l"], ["large"]],
            "XL": [["xl"], ["extra", "large"]],
            "XXL": [["xxl"], ["2xl"], ["double", "xl"], ["double", "extra", "large"]],
            "6": [["6"], ["six"]], "7": [["7"], ["seven"]], "8": [["8"], ["eight"]],
            "9": [["9"], ["nine"]], "10": [["10"], ["ten"]], "11": [["11"], ["eleven"]],
        }
        for k, v in active.items():
            if k == "category":
                cands = [
                    v.split(), [CATEGORY_SINGULAR[v]], ["t", "shirt"], ["tshirt"],
                    ["slides"], ["joggers"], ["trackpants"], ["hooded", "sweatshirt"],
                    ["polo"], ["tee"], ["tees"], ["windbreaker"], ["floaters"],
                    ["kicks"], ["trainers"], ["shoes"], ["bag", "pack"], ["wrist", "watch"],
                ]
                best = max((_find_phrase_end(new_words, c) or 0) for c in cands)
                end_idx[k] = best or len(new_words)
            elif k == "colour":
                cands = col_syns.get(v, [[v]])
                best = max((_find_phrase_end(new_words, c) or 0) for c in cands)
                end_idx[k] = best or len(new_words)
            elif k == "brand":
                end_idx[k] = _find_phrase_end(new_words, prod["brand"].split()) or len(new_words)
            elif k == "size":
                cands = size_syns.get(str(v).upper(), [[str(v)]])
                best = max((_find_phrase_end(new_words, c) or 0) for c in cands)
                end_idx[k] = best or len(new_words)
            elif k == "max_price":
                mp = int(v)
                p_pat = re.compile(
                    r"(?:₹\s*)?(?:"
                    + re.escape(str(mp))
                    + r"|"
                    + re.escape(f"{mp:,}")
                    + r"|"
                    + rf"{mp / 1000:g}k"
                    + r"|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|hazaar|sau|pandrah|satrah|dedh|dhai|saadhe)(?:\s+(?:one|two|three|four|five|six|seven|eight|nine|hundred|thousand|hazaar|sau)){1,4}"
                    + r")",
                    re.IGNORECASE,
                )
                m_p = p_pat.search(new_text)
                if m_p:
                    end_idx[k] = len(new_text[: m_p.end()].split())
                else:
                    end_idx[k] = len(new_words) - (len(cl.split()) if cl else 0)
        new_e = _compute_honest_earliest(new_words, active, end_idx, r["target"])
        out.append(_clone_with_text(r, new_text, new_e, "reordered_clauses"))
    return out


def perturb_conversational_filler(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    fillers = [["um"], ["like"], ["you", "know"], ["basically"], ["to", "be", "honest"], ["yaar"]]
    out = []
    for r in dev_rows:
        text = r["text"]
        old_e = r["earliest"]
        filler = rng.choice(fillers)
        # Insert at a safe clause/opening boundary so multi-word slots are never split
        m_op = DEV_OPENINGS_RE.match(text)
        if m_op:
            ins_pos = len(text[: m_op.end()].split())
        else:
            ins_pos = 0
        words = list(r["words"])
        new_words = words[:ins_pos] + filler + words[ins_pos:]
        shift = len(filler) if ins_pos < old_e else 0
        new_text = " ".join(new_words)
        out.append(_clone_with_text(r, new_text, old_e + shift, "conversational_filler"))
    return out


def perturb_material_negation(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    mats = ["leather", "suede", "denim", "canvas"]
    out = []
    for r in dev_rows:
        prod = catalogue_by_id[r["target"]]
        hay = (prod["title"] + " " + prod["description"]).lower()
        avail = [m for m in mats if not re.search(rf"\b{m}\b", hay)]
        if not avail:
            continue
        mat = avail[0] if "leather" in avail else rng.choice(avail)
        text = r["text"]
        t_low = text.lower()
        matched_cl = None
        for cl in sorted(DEV_CLOSURES, key=len, reverse=True):
            if t_low.endswith(cl):
                matched_cl = cl
                break
        if matched_cl:
            stem = text[: len(text) - len(matched_cl)].rstrip()
            cl_orig = text[len(text) - len(matched_cl):]
            new_text = f"{stem} not {mat} {cl_orig}"
        else:
            new_text = f"{text} not {mat}"
        out.append(
            _clone_with_text(
                r,
                new_text,
                r["earliest"],
                "material_negation",
                extra={"expected_excluded_tokens": [mat]},
            )
        )
    return out


def perturb_hindi_teens(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    teen_map = {
        1100: "gyarah sau",
        1200: "baarah sau",
        1500: "pandrah sau",
        1600: "solah sau",
        1700: "satrah sau",
    }
    patterns = {
        1100: r"(?:₹\s*)?(?:1,?100|1\.1k|eleven hundred|one thousand one hundred|gyarah sau)",
        1200: r"(?:₹\s*)?(?:1,?200|1\.2k|twelve hundred|one thousand two hundred|baarah sau)",
        1500: r"(?:₹\s*)?(?:1,?500|1\.5k|fifteen hundred|one thousand five hundred|pandrah sau|dedh hazaar)",
        1600: r"(?:₹\s*)?(?:1,?600|1\.6k|sixteen hundred|one thousand six hundred|solah sau)",
        1700: r"(?:₹\s*)?(?:1,?700|1\.7k|seventeen hundred|one thousand seven hundred|satrah sau)",
    }
    out = []
    for r in dev_rows:
        mp = r["filters"].get("max_price")
        if mp not in teen_map:
            continue
        pat = re.compile(patterns[mp], re.IGNORECASE)
        m = pat.search(r["text"])
        if not m:
            continue
        repl = teen_map[mp]
        if m.group(0).strip().lower() == repl:
            # Already exact Hindi teen (e.g. pandrah sau), still emit if replaceable or skip?
            # Replace with alternate spelling or skip to ensure text != orig["text"]
            continue
        # Preserve trailing punctuation if attached
        new_text = r["text"][: m.start()] + repl + r["text"][m.end():]
        old_prefix_len = len(r["text"][: m.start()].split())
        old_span_len = len(m.group(0).split())
        new_span_len = len(repl.split())
        delta = new_span_len - old_span_len
        old_e = r["earliest"]
        new_e = old_e + delta if old_prefix_len < old_e else old_e
        out.append(_clone_with_text(r, new_text, new_e, "hindi_teens"))
    return out


def perturb_price_format_variants(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    out = []
    idx_counter = 0
    for r in dev_rows:
        mp = r["filters"].get("max_price")
        if mp is None:
            continue
        # Find price number span at end of text or before closure
        pat = re.compile(
            r"(?:₹\s*)?(?:"
            + re.escape(str(mp))
            + r"|"
            + re.escape(f"{mp:,}")
            + r"|"
            + rf"{mp / 1000:g}k"
            + r"|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|hazaar|sau|pandrah|satrah|dedh|dhai|saadhe)(?:\s+(?:one|two|three|four|five|six|seven|eight|nine|hundred|thousand|hazaar|sau)){1,4}"
            + r")",
            re.IGNORECASE,
        )
        m = pat.search(r["text"])
        if not m:
            continue

        if mp == 4000 and idx_counter % 2 == 0:
            fmt = "4 hazaar"
        elif mp == 2500 and idx_counter % 2 == 0:
            fmt = "2.5 thousand"
        elif mp == 1500 and idx_counter % 3 == 0:
            fmt = "15 sau"
        else:
            choices = [f"₹{mp:,}/-", f"Rs.{mp}/-", f"{mp}-rupees"]
            fmt = choices[idx_counter % len(choices)]
        idx_counter += 1

        new_text = r["text"][: m.start()] + fmt + r["text"][m.end():]
        old_prefix_len = len(r["text"][: m.start()].split())
        delta = len(fmt.split()) - len(m.group(0).split())
        new_e = r["earliest"] + delta if old_prefix_len < r["earliest"] else r["earliest"]

        if new_text.strip() == r["text"].strip():
            continue
        out.append(_clone_with_text(r, new_text, new_e, "price_format_variants"))
    return out


def perturb_asr_noise(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> list[dict]:
    replacements = [
        (re.compile(r"\bsneakers\b", re.IGNORECASE), "sneekers"),
        (re.compile(r"\bsandals\b", re.IGNORECASE), "sandels"),
        (re.compile(r"\bstrydo\b", re.IGNORECASE), "strydoo"),
        (re.compile(r"\burbanyx\b", re.IGNORECASE), "urbanyxx"),
        (re.compile(r"\bjacket\b", re.IGNORECASE), "jackett"),
        (re.compile(r"\bsize 8\b", re.IGNORECASE), "size ate"),
        (re.compile(r"\bhoodie\b", re.IGNORECASE), "hoody"),
        (re.compile(r"\bt-shirt\b", re.IGNORECASE), "tshirt"),
        (re.compile(r"\bt shirt\b", re.IGNORECASE), "tshirt"),
        (re.compile(r"\btrack pants\b", re.IGNORECASE), "trackpants"),
        (re.compile(r"\bdark blue\b", re.IGNORECASE), "navy blue"),
        (re.compile(r"\bcharcoal\b", re.IGNORECASE), "grey"),
    ]
    out = []
    for r in dev_rows:
        text = r["text"]
        old_e = r["earliest"]
        applied = 0
        for pat, repl in replacements:
            m = pat.search(text)
            if m:
                prefix_len = len(text[: m.start()].split())
                delta = len(repl.split()) - len(m.group(0).split())
                text = text[: m.start()] + repl + text[m.end():]
                if prefix_len < old_e:
                    old_e += delta
                applied += 1
                if applied >= 2:
                    break
        if applied == 0 or text.strip() == r["text"].strip():
            continue
        out.append(_clone_with_text(r, text, old_e, "asr_noise"))
    return out


PERTURBATION_GENERATORS = {
    "swapped_closures": perturb_swapped_closures,
    "stripped_punctuation": perturb_stripped_punctuation,
    "standalone_em_dashes": perturb_standalone_em_dashes,
    "reordered_clauses": perturb_reordered_clauses,
    "conversational_filler": perturb_conversational_filler,
    "material_negation": perturb_material_negation,
    "hindi_teens": perturb_hindi_teens,
    "price_format_variants": perturb_price_format_variants,
    "asr_noise": perturb_asr_noise,
}


def generate_all_perturbations(dev_rows: list[dict], catalogue_by_id: dict[str, dict], seed: int = 42) -> dict[str, list[dict]]:
    return {
        name: fn(dev_rows, catalogue_by_id, seed=seed)
        for name, fn in PERTURBATION_GENERATORS.items()
    }


def evaluate_suite(name: str, requests: list[dict]) -> dict:
    results, per_word = evaluate.run(Agent, requests)
    s = evaluate.summarise(results)
    ms = sorted(per_word)
    mean_ms = 1000 * statistics.mean(ms) if ms else 0.0
    p95_ms = 1000 * ms[int(0.95 * (len(ms) - 1))] if ms else 0.0

    fa = evaluate.filter_accuracy(results)
    slot_acc = dict(fa[1]) if fa else {}

    # Compute min_price accuracy explicitly on requests with min_price in filters_gold
    min_rows = [
        r for r in results
        if r["filters_reported"] is not None and r["filters_gold"] and r["filters_gold"].get("min_price") is not None
    ]
    if min_rows:
        min_match = sum(
            str(r["filters_reported"].get("min_price")).lower() == str(r["filters_gold"].get("min_price")).lower()
            for r in min_rows
        ) / len(min_rows)
    else:
        min_match = None

    return {
        "name": name,
        "requests": s["requests"],
        "accuracy": round(s["accuracy"], 4),
        "wrong_commits": s["wrong_commits"],
        "requests_with_wrong_commit": s["requests_with_wrong_commit"],
        "early_words": round(s["early_words"], 3),
        "early_share": round(s["early_share"], 4),
        "oracle_share": round(s["oracle_share"], 4) if s["oracle_share"] is not None else None,
        "searches": round(s["searches"], 3),
        "wasted": round(s["wasted"], 3),
        "latency_ms_word": round(mean_ms, 3),
        "p95_ms": round(p95_ms, 3),
        "score": round(s["score"], 2),
        "slot_accuracy": {k: round(v, 4) for k, v in slot_acc.items()},
        "min_price_acc": round(min_match, 4) if min_match is not None else None,
        "min_price_n": len(min_rows),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate Agent across multi-datasets and dev.jsonl perturbations.")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--generate-heldout", action="store_true", help="Regenerate data/synthetic_heldout.jsonl")
    ap.add_argument("--strict", action="store_true", help="Fail if external or held-out datasets are missing")
    ap.add_argument("--save-json", help="Save full metrics snapshot JSON to this path")
    args = ap.parse_args()

    heldout_path = REPO_ROOT / "data" / "synthetic_heldout.jsonl"
    if args.generate_heldout or not heldout_path.exists():
        synthetic_rows = generate_synthetic_heldout(seed=args.seed)
        heldout_path.parent.mkdir(parents=True, exist_ok=True)
        with open(heldout_path, "w", encoding="utf-8") as fh:
            for r in synthetic_rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"Generated {len(synthetic_rows)} rows -> {heldout_path}")

    datasets_to_run: list[tuple[str, Path]] = [
        ("dev.jsonl", REPO_ROOT / "dev.jsonl"),
        ("data/tune.jsonl", REPO_ROOT / "data" / "tune.jsonl"),
        ("data/holdout.jsonl", REPO_ROOT / "data" / "holdout.jsonl"),
        ("data/external_ionio.jsonl", REPO_ROOT / "data" / "external_ionio.jsonl"),
        ("data/external_esci.jsonl", REPO_ROOT / "data" / "external_esci.jsonl"),
        ("data/synthetic_heldout.jsonl", heldout_path),
    ]

    metrics_out: list[dict] = []
    for label, path in datasets_to_run:
        if not path.exists():
            msg = f"WARNING: missing dataset {path}"
            if args.strict:
                print(f"ERROR: {msg}", file=sys.stderr)
                return 1
            print(msg, file=sys.stderr)
            continue
        metrics_out.append(evaluate_suite(label, load_jsonl(path)))

    dev_rows = load_jsonl(REPO_ROOT / "dev.jsonl")
    cat_by_id = load_catalogue_by_id()
    perts = generate_all_perturbations(dev_rows, cat_by_id, seed=args.seed)
    for pert_name, pert_rows in perts.items():
        metrics_out.append(evaluate_suite(f"pert:{pert_name}", pert_rows))

    # Print unified table
    header = (
        f"{'Dataset / Suite':32} | {'N':>4} | {'Acc':>6} | {'Wrong':>5} | "
        f"{'Early':>6} | {'Srch/R':>6} | {'Lat(ms)':>7} | {'Score':>6} | {'maxP / minP':>13}"
    )
    print("\n" + header)
    print("-" * len(header))
    for m in metrics_out:
        max_p = m["slot_accuracy"].get("max_price")
        max_s = f"{max_p:.2f}" if max_p is not None else " n/a"
        min_s = f"{m['min_price_acc']:.2f}" if m["min_price_acc"] is not None else " n/a"
        print(
            f"{m['name']:32} | {m['requests']:4d} | {m['accuracy']:6.3f} | "
            f"{m['wrong_commits']:5d} | {m['early_share']:5.1%} | {m['searches']:6.2f} | "
            f"{m['latency_ms_word']:7.2f} | {m['score']:6.1f} | {max_s:>5} / {min_s:>5}"
        )

    if args.save_json:
        out_path = Path(args.save_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"seed": args.seed, "suites": metrics_out}
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nSaved snapshot JSON -> {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
