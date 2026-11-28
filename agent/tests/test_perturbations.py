"""Unit tests for Phase 0 perturbation invariants, synthetic_heldout.jsonl, and external datasets."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import search  # noqa: E402
from scripts.eval_perturbations import (  # noqa: E402
    PERTURBATION_GENERATORS,
    load_catalogue_by_id,
    load_jsonl,
    _matches_exclusions,
)


DEV_PATH = REPO_ROOT / "dev.jsonl"
SYNTHETIC_HELDOUT_PATH = REPO_ROOT / "data" / "synthetic_heldout.jsonl"
EXTERNAL_IONIO_PATH = REPO_ROOT / "data" / "external_ionio.jsonl"
EXTERNAL_ESCI_PATH = REPO_ROOT / "data" / "external_esci.jsonl"

DEV_OPENING_PREFIXES = (
    "looking for ",
    "get me ",
    "hey, do you have any ",
    "show me ",
    "i need ",
    "hi, i want ",
    "do you have ",
    "can you find me ",
    "i'm looking for ",
    "i'd like ",
    "mere liye ",
    "kya aapke paas ",
    "bhaiya, dikhao ",
    "mujhe ",
    "ek ",
)


class TestPerturbationInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev_rows = load_jsonl(DEV_PATH)
        cls.dev_by_id = {r["id"]: r for r in cls.dev_rows}
        cls.cat_by_id = load_catalogue_by_id()

    def test_all_nine_perturbations_deterministic_and_label_preserving(self):
        self.assertEqual(len(PERTURBATION_GENERATORS), 9)
        for name, gen_fn in PERTURBATION_GENERATORS.items():
            with self.subTest(perturbation=name):
                rows_a = gen_fn(self.dev_rows, self.cat_by_id, seed=42)
                rows_b = gen_fn(self.dev_rows, self.cat_by_id, seed=42)
                self.assertGreater(len(rows_a), 0, f"{name} produced 0 rows")
                self.assertEqual(rows_a, rows_b, f"{name} is not deterministic for seed=42")

                seen_ids = set()
                for row in rows_a:
                    self.assertGreaterEqual(
                        set(row.keys()),
                        {"id", "text", "words", "filters", "target", "earliest", "tags"},
                    )
                    self.assertNotIn(row["id"], seen_ids)
                    seen_ids.add(row["id"])

                    orig_id = row["id"].split("__")[0]
                    orig = self.dev_by_id[orig_id]
                    self.assertNotEqual(row["text"], orig["text"], f"{row['id']} text unchanged")
                    self.assertEqual(row["words"], row["text"].split())
                    self.assertGreaterEqual(row["earliest"], 1)
                    self.assertLessEqual(row["earliest"], len(row["words"]))
                    self.assertEqual(row["target"], orig["target"])
                    self.assertEqual(row["filters"], orig["filters"])

                    prod = self.cat_by_id[row["target"]]
                    active = {k: v for k, v in row["filters"].items() if v is not None}
                    hits = search.search("", active, k=10)
                    self.assertEqual(len(hits), 1)
                    self.assertEqual(hits[0]["product_id"], row["target"])
                    self.assertTrue(
                        _matches_exclusions(
                            prod,
                            row.get("expected_excluded"),
                            row.get("expected_excluded_tokens"),
                        )
                    )


class TestSyntheticHeldoutIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_jsonl(SYNTHETIC_HELDOUT_PATH)
        cls.dev_rows = load_jsonl(DEV_PATH)
        cls.cat_by_id = load_catalogue_by_id()

    def test_count_schema_and_novelty(self):
        self.assertGreaterEqual(len(self.rows), 100)
        self.assertLessEqual(len(self.rows), 150)

        dev_texts = {r["text"].lower() for r in self.dev_rows}
        seen_ids = set()
        for r in self.rows:
            self.assertGreaterEqual(
                set(r.keys()),
                {"id", "text", "words", "filters", "target", "earliest", "tags"},
            )
            self.assertNotIn(r["id"], seen_ids)
            seen_ids.add(r["id"])
            self.assertEqual(r["words"], r["text"].split())
            self.assertGreaterEqual(r["earliest"], 1)
            self.assertLessEqual(r["earliest"], len(r["words"]))
            t_low = r["text"].lower()
            self.assertNotIn(t_low, dev_texts)
            for op in DEV_OPENING_PREFIXES:
                self.assertFalse(
                    t_low.startswith(op),
                    f"{r['id']} reuses dev.jsonl opening '{op}': {r['text']}",
                )

    def test_uniqueness_and_exclusions(self):
        for r in self.rows:
            self.assertIn(r["target"], self.cat_by_id)
            for pk in ("max_price", "min_price"):
                if r["filters"].get(pk) is not None:
                    self.assertIs(type(r["filters"][pk]), int)

            active = {k: v for k, v in r["filters"].items() if v is not None}
            exc_map = r.get("expected_excluded")
            exc_toks = r.get("expected_excluded_tokens")
            hits = [
                p
                for p in search.search("", active, k=200)
                if _matches_exclusions(p, exc_map, exc_toks)
            ]
            self.assertEqual(
                len(hits),
                1,
                f"{r['id']} not unique ({len(hits)} hits): {active}, {exc_map}, {exc_toks}",
            )
            self.assertEqual(hits[0]["product_id"], r["target"])

    def test_feature_and_category_coverage(self):
        cats = {r["filters"]["category"] for r in self.rows}
        all_cats = {p["category"] for p in self.cat_by_id.values()}
        self.assertEqual(cats, all_cats)

        min_price_rows = [r for r in self.rows if r["filters"].get("min_price") is not None]
        self.assertGreaterEqual(len(min_price_rows), 20)
        self.assertTrue(any(r["filters"]["min_price"] < 200 for r in min_price_rows))

        corr_rows = [r for r in self.rows if "correction" in r["tags"]]
        self.assertGreaterEqual(len(corr_rows), 20)
        self.assertTrue(any("—" in r["words"] for r in corr_rows))
        self.assertTrue(any(r["filters"].get("size") is None for r in corr_rows))

        hi_rows = [r for r in self.rows if "code_mixed" in r["tags"]]
        self.assertGreaterEqual(len(hi_rows), 20)
        joined_hi = " ".join(r["text"].lower() for r in hi_rows)
        for teen in ("gyarah", "baarah", "terah", "chaudah", "pandrah", "solah", "satrah", "atharah", "unnis"):
            self.assertIn(teen, joined_hi, f"Missing Hindi teen '{teen}' in synthetic_heldout.jsonl")

        neg_rows = [r for r in self.rows if "negation" in r["tags"]]
        self.assertGreaterEqual(len(neg_rows), 20)
        self.assertTrue(any("expected_excluded" in r for r in neg_rows))
        self.assertTrue(any("expected_excluded_tokens" in r for r in neg_rows))


class TestExternalDatasetsIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat_by_id = load_catalogue_by_id()
        cls.ionio = load_jsonl(EXTERNAL_IONIO_PATH)
        cls.esci = load_jsonl(EXTERNAL_ESCI_PATH)

    def _check_dataset(self, rows: list[dict], lo: int, hi: int, name: str):
        self.assertGreaterEqual(len(rows), lo, f"{name} count {len(rows)} < {lo}")
        self.assertLessEqual(len(rows), hi, f"{name} count {len(rows)} > {hi}")
        seen_ids = set()
        for r in rows:
            self.assertGreaterEqual(
                set(r.keys()),
                {"id", "text", "words", "filters", "target", "earliest", "tags"},
            )
            self.assertNotIn(r["id"], seen_ids)
            seen_ids.add(r["id"])
            self.assertEqual(r["words"], r["text"].split())
            self.assertGreaterEqual(r["earliest"], 1)
            self.assertLessEqual(r["earliest"], len(r["words"]))
            self.assertTrue(r["tags"])
            self.assertIn(r["target"], self.cat_by_id)
            for pk in ("max_price", "min_price"):
                if r["filters"].get(pk) is not None:
                    self.assertIs(type(r["filters"][pk]), int)
            active = {k: v for k, v in r["filters"].items() if v is not None}
            hits = search.search("", active, k=10)
            self.assertEqual(len(hits), 1, f"{r['id']} not unique: {active}")
            self.assertEqual(hits[0]["product_id"], r["target"])

            # Verify active filter slots actually have evidence in text (and no .5 half-size / unit mangling)
            t_no_poss = re.sub(r"['’]s\b", "", r["text"], flags=re.IGNORECASE)
            self.assertIsNone(re.search(r"\b\d+\.5\b", t_no_poss), f"{r['id']} contains .5 half-size: {r['text']}")
            self.assertIsNone(re.search(r"\bRs\.?\s*\d+\s+days\b", t_no_poss, re.IGNORECASE), f"{r['id']} mangled price/days: {r['text']}")
            if active.get("size"):
                sz = str(active["size"])
                sz_aliases = {
                    "XS": ("xs", "extra small", "extra-small"),
                    "S": ("s", "small"),
                    "M": ("m", "medium", "med"),
                    "L": ("l", "large"),
                    "XL": ("xl", "extra large", "extra-large"),
                    "XXL": ("xxl", "2xl", "double xl"),
                }
                cands = sz_aliases.get(sz.upper(), (sz.lower(),))
                self.assertTrue(
                    any(re.search(rf"(?<![\w\-]){re.escape(c)}(?![\w\-])", t_no_poss, re.IGNORECASE) for c in cands),
                    f"{r['id']} size '{sz}' missing in text: {r['text']}",
                )
            if active.get("brand"):
                self.assertIsNotNone(
                    re.search(rf"\b{re.escape(active['brand'])}\b", t_no_poss, re.IGNORECASE),
                    f"{r['id']} brand '{active['brand']}' missing in text: {r['text']}",
                )
            for pk in ("min_price", "max_price"):
                if active.get(pk) is not None:
                    pv = int(active[pk])
                    p_opts = [str(pv), f"{pv:,}", f"{pv / 1000:g}k"]
                    self.assertTrue(
                        any(re.search(rf"(?<![\d]){re.escape(o)}(?![\d])", t_no_poss, re.IGNORECASE) for o in p_opts),
                        f"{r['id']} {pk}={pv} missing in text: {r['text']}",
                    )

    def test_ionio_integrity(self):
        self._check_dataset(self.ionio, 150, 200, "external_ionio.jsonl")

    def test_esci_integrity(self):
        self._check_dataset(self.esci, 80, 100, "external_esci.jsonl")

    def test_combined_category_coverage(self):
        all_cats = {p["category"] for p in self.cat_by_id.values()}
        ext_cats = {r["filters"]["category"] for r in self.ionio + self.esci}
        self.assertEqual(ext_cats, all_cats)


if __name__ == "__main__":
    unittest.main()
