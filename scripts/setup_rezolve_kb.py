"""Upload catalogue.csv to Rezolve Labs Managed Knowledge Base and poll until ready."""

import argparse
import json
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent.rezolve_client import RezolveClient, RezolveError


def main() -> int:
    ap = argparse.ArgumentParser(description="Create/upload Rezolve Labs KB for catalogue.csv.")
    ap.add_argument("--name", default="PS1 catalogue", help="Knowledge base display name.")
    ap.add_argument("--catalogue", default=str(REPO_ROOT / "catalogue.csv"))
    ap.add_argument("--kb-id", default=os.getenv("REZOLVE_KB_ID", ""), help="Reuse an existing KB ID instead of creating one.")
    ap.add_argument("--timeout", type=float, default=120.0, help="Document ready poll timeout seconds.")
    args = ap.parse_args()

    api_key = os.getenv("REZOLVE_API_KEY", "").strip()
    if not api_key:
        print(
            "ERROR: REZOLVE_API_KEY is not set.\n"
            "Export your Rezolve Labs API key first:\n"
            "  export REZOLVE_API_KEY='your-key-here'\n"
            "  python3 scripts/setup_rezolve_kb.py",
            file=sys.stderr,
        )
        return 2

    cat_path = Path(args.catalogue)
    if not cat_path.is_file():
        print(f"ERROR: Catalogue file not found: {cat_path}", file=sys.stderr)
        return 2

    client = RezolveClient(api_key=api_key, kb_id=args.kb_id or None, timeout=10.0)
    try:
        kb_id = args.kb_id.strip() if args.kb_id.strip() else client.create_knowledge_base(args.name)
        print(f"Knowledge Base ID: {kb_id}")
        doc_id = client.upload_document(kb_id, cat_path)
        print(f"Uploaded document ID: {doc_id} — polling until ready...")
        info = client.wait_until_ready(kb_id, doc_id, timeout_s=args.timeout)
        print("Document READY:")
        print(json.dumps(info, indent=2, default=str))
        print(f"\nExport to enable live Rezolve search:\n  export REZOLVE_KB_ID='{kb_id}'")
    except RezolveError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
