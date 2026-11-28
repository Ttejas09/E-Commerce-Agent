"""Build in-memory static filter vocabularies from vocab_snapshot.json (or CSV fallback)."""

import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, Optional, Set

_DEFAULT_CSV = Path(__file__).resolve().parent.parent / "catalogue.csv"
_DEFAULT_SNAPSHOT = Path(__file__).resolve().parent / "vocab_snapshot.json"


def _load_snapshot(snapshot_path: Path = _DEFAULT_SNAPSHOT):
    """Load precomputed non-product filter vocabularies from JSON."""
    data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return (
        set(data["categories"]),
        set(data["brands"]),
        dict(data["brands_lower"]),
        set(data["colours"]),
        {k: set(v) for k, v in data["category_sizes"].items()},
        {k: set(v) for k, v in data["size_categories"].items()},
        {k: set(v) for k, v in data["brand_categories"].items()},
        {k: set(v) for k, v in data["category_brands"].items()},
        set(data["all_sizes"]),
    )


def _build_index(csv_path: Path = _DEFAULT_CSV):
    """Read catalogue.csv filter taxonomy columns once and return all index structures."""
    categories: Set[str] = set()
    brands_original: Set[str] = set()
    brands_lower: Dict[str, str] = {}
    colours: Set[str] = set()
    category_sizes: Dict[str, Set[str]] = defaultdict(set)
    size_categories: Dict[str, Set[str]] = defaultdict(set)
    brand_categories: Dict[str, Set[str]] = defaultdict(set)
    category_brands: Dict[str, Set[str]] = defaultdict(set)
    all_sizes: Set[str] = set()

    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            cat = row.get("category", "").strip().lower()
            brand = row.get("brand", "").strip()
            colour = row.get("colour", "").strip().lower()
            size = row.get("size", "").strip()

            if cat:
                categories.add(cat)
            if brand:
                brands_original.add(brand)
                brands_lower[brand.lower()] = brand
                if cat:
                    brand_categories[brand.lower()].add(cat)
                    category_brands[cat].add(brand.lower())
            if colour:
                colours.add(colour)
            if size:
                s_low = size.lower()
                all_sizes.add(s_low)
                if cat:
                    category_sizes[cat].add(s_low)
                    size_categories[s_low].add(cat)

    return (
        categories,
        brands_original,
        brands_lower,
        colours,
        dict(category_sizes),
        dict(size_categories),
        dict(brand_categories),
        dict(category_brands),
        all_sizes,
    )


(
    CATEGORIES,
    BRANDS,
    BRANDS_LOWER,
    COLOURS,
    CATEGORY_SIZES,
    SIZE_CATEGORIES,
    BRAND_CATEGORIES,
    CATEGORY_BRANDS,
    ALL_SIZES,
) = _load_snapshot(_DEFAULT_SNAPSHOT) if _DEFAULT_SNAPSHOT.is_file() else _build_index()

# Dynamically derive single-category brand exclusivity and single-category size exclusivity
BRAND_EXCLUSIVE_CATEGORY: Dict[str, str] = {
    b: sorted(cats)[0] for b, cats in BRAND_CATEGORIES.items() if len(cats) == 1
}

SIZE_EXCLUSIVE_CATEGORY: Dict[str, str] = {
    s: sorted(cats)[0] for s, cats in SIZE_CATEGORIES.items() if len(cats) == 1
}


def reindex_catalogue(csv_path: Path) -> None:
    """Rebuild all static indices from an alternative or updated catalogue CSV."""
    global CATEGORIES, BRANDS, BRANDS_LOWER, COLOURS
    global CATEGORY_SIZES, SIZE_CATEGORIES, BRAND_CATEGORIES, CATEGORY_BRANDS
    global ALL_SIZES, BRAND_EXCLUSIVE_CATEGORY, SIZE_EXCLUSIVE_CATEGORY

    (
        CATEGORIES,
        BRANDS,
        BRANDS_LOWER,
        COLOURS,
        CATEGORY_SIZES,
        SIZE_CATEGORIES,
        BRAND_CATEGORIES,
        CATEGORY_BRANDS,
        ALL_SIZES,
    ) = _build_index(csv_path)

    BRAND_EXCLUSIVE_CATEGORY = {
        b: sorted(cats)[0] for b, cats in BRAND_CATEGORIES.items() if len(cats) == 1
    }
    SIZE_EXCLUSIVE_CATEGORY = {
        s: sorted(cats)[0] for s, cats in SIZE_CATEGORIES.items() if len(cats) == 1
    }


def is_valid_size(size: str, category: Optional[str] = None) -> bool:
    """Check whether size is valid, optionally within a specific category."""
    s = size.lower()
    if category is not None:
        cat_sizes = CATEGORY_SIZES.get(category.lower(), set())
        return s in cat_sizes
    return s in ALL_SIZES


def get_categories_for_size(size: str) -> Set[str]:
    """Return the set of categories that carry size."""
    return SIZE_CATEGORIES.get(size.lower(), set())


def get_categories_for_brand(brand: str) -> Set[str]:
    """Return the set of categories that brand produces."""
    return BRAND_CATEGORIES.get(brand.lower(), set())
