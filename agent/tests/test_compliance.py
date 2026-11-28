"""Compliance tests: stdlib-only runtime agent/, zero eval leakage, and zero uncounted lookups."""

import ast
import builtins
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from agent.agent import Agent
from evaluate import Tools

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
AGENT_DIR = REPO_ROOT / "agent"

FORBIDDEN_DATASET_NAMES = (
    "dev.jsonl",
    "tune.jsonl",
    "holdout.jsonl",
    "external_ionio.jsonl",
    "external_esci.jsonl",
    "synthetic_heldout.jsonl",
    "dev_results.jsonl",
)


def _runtime_agent_files():
    return sorted(
        p for p in AGENT_DIR.glob("*.py")
        if p.name != "__init__.py"
    )


class TestComplianceAndAccounting(unittest.TestCase):
    def test_agent_runtime_imports_only_stdlib_and_local_agent(self):
        stdlib_names = set(getattr(sys, "stdlib_module_names", ()))
        allowed_local = {p.stem for p in _runtime_agent_files()} | {"agent"}
        for py_path in _runtime_agent_files():
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(
                            top,
                            stdlib_names | allowed_local,
                            f"Non-stdlib import {alias.name!r} in {py_path.name}",
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertIn(
                        top,
                        stdlib_names | allowed_local,
                        f"Non-stdlib from-import {node.module!r} in {py_path.name}",
                    )

    def test_no_dataset_reads_or_product_search_bypasses_in_agent_source(self):
        for py_path in _runtime_agent_files():
            src = py_path.read_text(encoding="utf-8")
            for forbidden in FORBIDDEN_DATASET_NAMES:
                self.assertNotIn(
                    forbidden,
                    src,
                    f"Dataset reference {forbidden!r} found in {py_path.name}",
                )
            self.assertNotIn("import search", src, f"Direct search.py import found in {py_path.name}")
            if py_path.name != "catalogue_index.py":
                self.assertNotIn("catalogue.csv", src, f"Direct catalogue.csv reference in {py_path.name}")

    def test_vocab_snapshot_prevents_runtime_catalogue_csv_open(self):
        snap_path = AGENT_DIR / "vocab_snapshot.json"
        self.assertTrue(snap_path.is_file(), "agent/vocab_snapshot.json must exist")
        real_open = builtins.open
        opened_files = []

        def tracking_open(file, *args, **kwargs):
            opened_files.append(str(file))
            return real_open(file, *args, **kwargs)

        with patch("builtins.open", side_effect=tracking_open):
            tools = Tools()
            agent = Agent(tools)
            agent.start("compliance-001")
            for w in ["black", "Pacevo", "running", "shoes", "size", "9", "under", "4000", "please"]:
                agent.observe(w)
            pid = agent.finish()

        self.assertEqual(pid, "P0063")
        self.assertGreaterEqual(tools.searches, 1)
        for fpath in opened_files:
            self.assertNotIn("catalogue.csv", fpath, f"Runtime Agent unexpectedly opened {fpath}")
            for ds in FORBIDDEN_DATASET_NAMES:
                self.assertNotIn(ds, fpath, f"Runtime Agent unexpectedly opened {fpath}")


if __name__ == "__main__":
    unittest.main()
