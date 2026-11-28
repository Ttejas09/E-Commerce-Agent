"""Adversarial stress testing against challenging unseen query patterns."""

import unittest
from agent.agent import Agent
from evaluate import Tools
from search import load_catalogue

_CATALOGUE_BY_ID = {row["product_id"]: row for row in load_catalogue()}

TEST_CASES = [
    # 1. Negative constraints
    {
        "id": "adv-neg-1",
        "text": "running shoes size 9 under 5000 not black Pacevo",
        "expected_filters": {
            "category": "running shoes",
            "size": "9",
            "brand": "Pacevo",
            "max_price": 5000,
        },
        "expected_excluded": {"colour": {"black"}},
        "assert_final_price_bounds": True,
    },
    # 2. Double corrections
    {
        "id": "adv-corr-2",
        "text": "Strydo running shoes size 7 wait size 8 actually size 9 in navy blue",
        "expected_filters": {"brand": "Strydo", "category": "running shoes", "size": "9", "colour": "navy"}
    },
    {
        "id": "adv-corr-3",
        "text": "show me black no wait blue make that red Pacevo sneakers size 10",
        "expected_filters": {"colour": "red", "brand": "Pacevo", "category": "sneakers", "size": "10"}
    },
    # 3. Conversational filler and unusual word orders
    {
        "id": "adv-filler-1",
        "text": "um like you know I really need something like Urbanyx black jacket size L",
        "expected_filters": {"brand": "Urbanyx", "colour": "black", "category": "jackets", "size": "L"}
    },
    {
        "id": "adv-order-1",
        "text": "size 10 UK blue running shoes from Pacevo under 5000 please",
        "expected_filters": {"size": "10", "colour": "blue", "category": "running shoes", "brand": "Pacevo", "max_price": 5000}
    },
    # 4. Range and budget expressions
    {
        "id": "adv-price-1",
        "text": "Tanaro kurta between 1000 and 1500 in maroon size M",
        "expected_filters": {
            "brand": "Tanaro",
            "category": "kurtas",
            "colour": "maroon",
            "size": "M",
            "min_price": 1000,
            "max_price": 1500,
        },
        "assert_final_price_bounds": True,
    },
    {
        "id": "adv-price-2",
        "text": "Sonquil headphones around 7k in blue for my sister",
        "expected_filters": {
            "brand": "Sonquil",
            "category": "headphones",
            "colour": "blue",
            "max_price": 7000,
        },
        "assert_final_price_bounds": True,
    },
    # 5. Brand and category typos
    {
        "id": "adv-typo-1",
        "text": "strydoo green running sneekers size 9 under 6000",
        "expected_filters": {"brand": "Strydo", "colour": "green", "category": "running shoes", "size": "9", "max_price": 6000}
    },
    {
        "id": "adv-typo-2",
        "text": "urbanyxx black sandels size 7 budget 800",
        "expected_filters": {"brand": "Urbanyx", "colour": "black", "category": "sandals", "size": "7", "max_price": 800}
    },
    # 6. Unseen Hinglish phrasings
    {
        "id": "adv-hi-1",
        "text": "mujhe ek badhiya sa Loomsy safed kurta chahiye size XL do hazaar tak",
        "expected_filters": {"brand": "Loomsy", "colour": "white", "category": "kurtas", "size": "XL", "max_price": 2000}
    },
    {
        "id": "adv-hi-2",
        "text": "kya aapke paas kaala joota hai Kudova brand aath number",
        "expected_filters": {"colour": "black", "category": "sneakers", "brand": "Kudova", "size": "8"}
    },
    # 7. Blunt abrupt ending (no closure words whatsoever)
    {
        "id": "adv-blunt-1",
        "text": "black Pacevo running shoes size 9 4000",
        "expected_filters": {"colour": "black", "brand": "Pacevo", "category": "running shoes", "size": "9", "max_price": 4000}
    },
    # 8. Unseen synonyms
    {
        "id": "adv-syn-1",
        "text": "Pacevo charcoal polo size XL under 1000",
        "expected_filters": {"brand": "Pacevo", "colour": "grey", "category": "t-shirts", "size": "XL", "max_price": 1000}
    },
    {
        "id": "adv-syn-2",
        "text": "dark blue kicks size 9 by Kudova",
        "expected_filters": {"colour": "navy", "category": "sneakers", "size": "9", "brand": "Kudova"}
    },
    # 9. Waist size only without category
    {
        "id": "adv-waist-1",
        "text": "Urbanyx in blue 32 waist max 2000 for college",
        "expected_filters": {"brand": "Urbanyx", "colour": "blue", "size": "32", "category": "jeans", "max_price": 2000}
    }
]

# Known Track A baseline gaps — tracked here under @unittest.expectedFailure until M3 fixes them.
TEST_CASES_TRACK_A = [
    {
        "id": "adv-neg-coord",
        "text": "running shoes anything except black or red under 3500",
        "expected_filters": {"category": "running shoes", "max_price": 3500},
        "absent_filters": ["colour"],
        "expected_excluded": {"colour": {"black", "red"}},
    },
    {
        "id": "adv-neg-mat",
        "text": "Loomsy navy sneakers size 8 not suede",
        "expected_filters": {"brand": "Loomsy", "colour": "navy", "category": "sneakers", "size": "8"},
        "expected_excluded_tokens": {"suede"},
        "expected_final_id": "P0157",
    },
    {
        "id": "adv-price-not-less",
        "text": "white sneakers not less than 4000 but not exceeding 6000",
        "expected_filters": {"colour": "white", "category": "sneakers", "min_price": 4000, "max_price": 6000},
    },
    {
        "id": "adv-price-hazaar-digit",
        "text": "black jacket budget 4 hazaar tak",
        "expected_filters": {"colour": "black", "category": "jackets", "max_price": 4000},
    },
    {
        "id": "adv-teen-13",
        "text": "Tanaro maroon kurta size M terah sau tak",
        "expected_filters": {"brand": "Tanaro", "colour": "maroon", "category": "kurtas", "size": "M", "max_price": 1300},
        "expected_final_id": "P0555",
    },
    {
        "id": "adv-emdash-multislot",
        "text": "black jacket medium — wait, white shirt large",
        "expected_filters": {"colour": "white", "category": "shirts", "size": "L"},
        "min_version": 2,
    },
]


class TestAdversarialInputs(unittest.TestCase):
    def setUp(self):
        self.tools = Tools()

    def _run_case(self, tc):
        agent = Agent(self.tools)
        agent.start(tc["id"])
        for w in tc["text"].split():
            agent.observe(w)
        final_id = agent.finish()
        self.assertIsNotNone(final_id, f"Agent returned None for: '{tc['text']}'")

        state = agent.extractor.state
        extracted = state.get_search_filters()
        expected = tc["expected_filters"]
        for k, v in expected.items():
            ext_val = str(extracted.get(k)).lower() if extracted.get(k) is not None else None
            exp_val = str(v).lower()
            self.assertEqual(ext_val, exp_val, f"Mismatch in {k} for '{tc['text']}' (got {ext_val}, expected {exp_val})")

        for k in tc.get("absent_filters", ()):
            self.assertIsNone(extracted.get(k), f"Expected {k} to be absent for '{tc['text']}', got {extracted.get(k)}")

        if "expected_excluded" in tc:
            for slot, vals in tc["expected_excluded"].items():
                got_exc = state.excluded.get(slot, set())
                self.assertEqual(got_exc, vals, f"Excluded mismatch for {slot} in '{tc['text']}': {got_exc} != {vals}")
                prod = _CATALOGUE_BY_ID[final_id]
                self.assertNotIn(prod[slot].lower(), vals, f"Final product {final_id} violated excluded {slot}={vals}")

        if "expected_excluded_tokens" in tc:
            got_tokens = getattr(state, "excluded_tokens", set())
            self.assertEqual(
                got_tokens,
                tc["expected_excluded_tokens"],
                f"excluded_tokens mismatch for '{tc['text']}': {got_tokens}",
            )

        if "expected_final_id" in tc:
            self.assertEqual(final_id, tc["expected_final_id"], f"Final product mismatch for '{tc['text']}'")

        if tc.get("assert_final_price_bounds"):
            if "max_price" in expected:
                self.assertLessEqual(_CATALOGUE_BY_ID[final_id]["price"], expected["max_price"])
            if "min_price" in expected:
                self.assertGreaterEqual(_CATALOGUE_BY_ID[final_id]["price"], expected["min_price"])

        if "min_version" in tc:
            self.assertGreaterEqual(state.version, tc["min_version"], f"Expected state.version >= {tc['min_version']}")

    def test_all_adversarial_cases(self):
        for tc in TEST_CASES:
            with self.subTest(case=tc["id"]):
                self._run_case(tc)

    def test_track_a_neg_coord(self):
        self._run_case(TEST_CASES_TRACK_A[0])

    def test_track_a_neg_mat(self):
        self._run_case(TEST_CASES_TRACK_A[1])

    def test_track_a_price_not_less(self):
        self._run_case(TEST_CASES_TRACK_A[2])

    def test_track_a_price_hazaar_digit(self):
        self._run_case(TEST_CASES_TRACK_A[3])

    def test_track_a_teen_13(self):
        self._run_case(TEST_CASES_TRACK_A[4])

    def test_track_a_emdash_multislot(self):
        self._run_case(TEST_CASES_TRACK_A[5])

    def test_bug01_confidence_persists_and_relax_updates(self):
        # Trailing polite word after early commit must keep confidence >= 0.94 and keep committed_product
        agent = Agent(Tools())
        agent.start("bug01-commit")
        for w in ["black", "Pacevo", "running", "shoes", "size", "9", "under", "4000", "please"]:
            out_commit = agent.observe(w)
        self.assertGreaterEqual(out_commit["confidence"], 0.94)
        out_trailing = agent.observe("thanks")
        self.assertGreaterEqual(out_trailing["confidence"], 0.94)
        fin = agent.finish()
        self.assertEqual(fin, "P0063")
        snap = agent.get_state_snapshot()
        self.assertGreaterEqual(snap["confidence"], 0.94)
        self.assertEqual(snap["committed_product"]["product_id"], "P0063")

        # Relaxed finish updates confidence from stale default
        agent2 = Agent(Tools())
        agent2.start("bug01-relax")
        for w in ["Loomsy", "kurta", "black", "size", "M"]:
            agent2.observe(w)
        fin2 = agent2.finish()
        self.assertIsNotNone(fin2)
        snap2 = agent2.get_state_snapshot()
        self.assertEqual(snap2["reason"], "finish_relaxed")
        self.assertNotEqual(snap2["confidence"], 0.5)

    def test_bug02_no_comma_vs_adjacent_correction(self):
        # Comma before 'no Audora' 8 tokens after 'Sonquil' must EXCLUDE Audora, NOT overwrite Sonquil
        self._run_case({
            "id": "bug02-brand-neg",
            "text": "Sonquil wireless earbuds black from ₹6000 to ₹7000, no Audora",
            "expected_filters": {"category": "headphones", "colour": "black", "brand": "Sonquil", "min_price": 6000, "max_price": 7000},
            "expected_excluded": {"brand": {"audora"}},
        })
        # Adjacent "'black, no, white'" overwrites cleanly
        self._run_case({
            "id": "bug02-adj-corr",
            "text": "black, no, white running shoes size 9",
            "expected_filters": {"colour": "white", "category": "running shoes", "size": "9"},
        })

    def test_bug03_and_bug06_currency_size_and_zero_waste_negation(self):
        # Explicit INR < 200 extracted while unlabelled < 200 rejected
        self._run_case({
            "id": "bug03-inr-199",
            "text": "Pacevo black sneakers size 8 starting from ₹199 under ₹5600/-",
            "expected_filters": {"brand": "Pacevo", "colour": "black", "category": "sneakers", "size": "8", "min_price": 199, "max_price": 5600},
        })
        self._run_case({
            "id": "bug03-usd-80",
            "text": "running shoes men's 10 black under 80 no Kudova by Pacevo",
            "expected_filters": {"category": "running shoes", "size": "10", "colour": "black", "brand": "Pacevo"},
            "absent_filters": ["max_price"],
            "expected_excluded": {"brand": {"kudova"}},
        })
        # Hazard quantities around numeric 6-11 must NOT set footwear size
        self._run_case({
            "id": "bug06-hazard-size",
            "text": "black Pacevo running shoes 10 percent off under 5000",
            "expected_filters": {"colour": "black", "brand": "Pacevo", "category": "running shoes", "max_price": 5000},
            "absent_filters": ["size"],
        })
        # Late 'not suede' on non-suede unique commit P0063 must NOT burn a finish() re-search
        tools = Tools()
        agent = Agent(tools)
        agent.start("bug06-zero-waste")
        for w in ["black", "Pacevo", "running", "shoes", "size", "9", "under", "4000", "please", "not", "suede"]:
            agent.observe(w)
        self.assertEqual(agent.finish(), "P0063")
        self.assertEqual(tools.searches, 1)


if __name__ == "__main__":
    unittest.main()
