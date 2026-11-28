"""18-query conformance & latency probe comparing Rezolve product discovery vs search.py."""

import argparse
import os
from pathlib import Path
import statistics
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import search as local_search
from agent.rezolve_client import RezolveClient, RezolveError
from evaluate import Tools


PROBE_CASES = [
    ("exact-multi-1", "", {"category": "running shoes", "colour": "black", "size": "9", "max_price": 4000}),
    ("exact-multi-2", "", {"category": "sneakers", "colour": "white", "size": "7", "brand": "Loomsy", "max_price": 4500}),
    ("exact-brand-kurta", "", {"category": "kurtas", "colour": "maroon", "brand": "Tanaro", "size": "XS", "max_price": 1500}),
    ("exact-min-price", "", {"category": "jackets", "brand": "Urbanyx", "size": "S", "min_price": 6000}),
    ("exact-band-price", "", {"category": "wallets", "colour": "black", "min_price": 700, "max_price": 1500}),
    ("exact-watch-price", "", {"category": "watches", "brand": "Tikkra", "max_price": 5000}),
    ("exact-jeans-waist", "", {"category": "jeans", "colour": "blue", "size": "32", "brand": "Urbanyx", "max_price": 2000}),
    ("exact-headphones", "", {"category": "headphones", "colour": "black", "max_price": 3000}),
    ("residual-denim", "denim", {"category": "jackets", "brand": "Urbanyx", "size": "S"}),
    ("residual-corduroy", "corduroy", {"category": "caps"}),
    ("residual-wireless", "wireless", {"category": "headphones", "max_price": 4000}),
    ("residual-running", "lightweight", {"category": "running shoes", "max_price": 3500}),
    ("broad-colour-only", "", {"category": "dresses", "colour": "pink"}),
    ("broad-brand-only", "", {"category": "track pants", "brand": "Zentrail"}),
    ("zero-hit-price", "", {"category": "watches", "brand": "Tikkra", "max_price": 50}),
    ("semantic-kicks", "running trainers", {}),
    ("semantic-kurti", "festive ethnic kurta", {}),
    ("semantic-backpack", "laptop travel backpack", {}),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Run 18-query live Rezolve conformance check.")
    ap.add_argument("--allow-unconfigured", action="store_true", help="Exit 0 with warning if Rezolve env vars are unset.")
    ap.add_argument("--limit", type=int, default=10)
    args = ap.parse_args()

    client = RezolveClient.from_env()
    if not client.enabled:
        msg = (
            "Rezolve env vars not configured (need both REZOLVE_API_KEY and REZOLVE_KB_ID). "
            f"Prepared {len(PROBE_CASES)} conformance probes; run setup_rezolve_kb.py first."
        )
        print(msg)
        return 0 if args.allow_unconfigured else 2

    tools = Tools()
    latencies = []
    exact_top1_matches = 0
    comparable = 0

    print(f"{'Case':<20} | {'LocalTop':<8} | {'RezTop':<8} | {'Hits':<4} | {'More':<5} | {'Lat(ms)':<8} | Match")
    print("-" * 78)
    try:
        for name, q, flt in PROBE_CASES:
            loc = local_search.search(query=q, filters=flt, k=args.limit)
            loc_top = loc[0]["product_id"] if loc else "-"
            try:
                res = client.search(query=q, filters=flt, limit=args.limit, tools=tools)
                latencies.append(res.latency_ms)
                rez_top = res.hits[0]["product_id"] if res.hits else "-"
                if flt:
                    comparable += 1
                    if rez_top == loc_top:
                        exact_top1_matches += 1
                match_str = "EQ" if rez_top == loc_top else "DIFF"
                print(
                    f"{name:<20} | {loc_top:<8} | {rez_top:<8} | {res.hit_count:<4} | "
                    f"{str(res.has_more):<5} | {res.latency_ms:>7.1f} | {match_str}"
                )
            except RezolveError as exc:
                print(f"{name:<20} | {loc_top:<8} | {'ERR':<8} | {'-':<4} | {'-':<5} | {'-':>7} | {exc}")
    finally:
        client.close()

    if latencies:
        p50 = statistics.median(latencies)
        p95 = sorted(latencies)[min(len(latencies) - 1, int(0.95 * len(latencies)))]
        print(f"\nSearches recorded: {tools.searches} | Exact structured top-1 agreement: {exact_top1_matches}/{comparable}")
        print(f"Latency p50={p50:.1f} ms | p95={p95:.1f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
