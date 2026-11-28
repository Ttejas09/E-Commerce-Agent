"""Offline vocabulary builder: snapshots non-product filter vocabularies from catalogue.csv."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Set


def extract_vocab_from_csv(csv_path: Path) -> Dict[str, Any]:
    """Read ONLY filter taxonomy columns (category, brand, colour, size) from CSV."""
    import csv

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

    return {
        "categories": sorted(categories),
        "brands": sorted(brands_original),
        "brands_lower": dict(sorted(brands_lower.items())),
        "colours": sorted(colours),
        "category_sizes": {k: sorted(v) for k, v in sorted(category_sizes.items())},
        "size_categories": {k: sorted(v) for k, v in sorted(size_categories.items())},
        "brand_categories": {k: sorted(v) for k, v in sorted(brand_categories.items())},
        "category_brands": {k: sorted(v) for k, v in sorted(category_brands.items())},
        "all_sizes": sorted(all_sizes),
    }


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Snapshot catalogue filter vocabularies for offline agent startup.")
    ap.add_argument("--csv", default=str(repo_root / "catalogue.csv"))
    ap.add_argument("--out", default=str(repo_root / "agent" / "vocab_snapshot.json"))
    args = ap.parse_args()

    vocab = extract_vocab_from_csv(Path(args.csv))
    out_path = Path(args.out)
    out_path.write_text(json.dumps(vocab, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote vocab snapshot -> {out_path} ({len(vocab['categories'])} categories, {len(vocab['brands'])} brands)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
