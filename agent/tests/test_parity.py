"""FastAPI REST & WebSocket parity tests verifying exact equivalence with evaluate.py Agent."""

import json
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent.agent import Agent
from evaluate import Tools

try:
    from fastapi.testclient import TestClient
    from api.main import app
    from api.routes import agent as agent_routes

    _HAS_FASTAPI = True
except ImportError:
    _HAS_FASTAPI = False


@unittest.skipUnless(_HAS_FASTAPI, "FastAPI/httpx installed only inside .venv")
class TestApiParityAndContract(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def _run_direct(self, req_id: str, words):
        tools = Tools()
        ag = Agent(tools)
        ag.start(req_id)
        commits = []
        for idx, w in enumerate(words, 1):
            out = ag.observe(w)
            if out and out.get("commit"):
                commits.append((idx, out["commit"]))
        fin = ag.finish()
        snap = ag.get_state_snapshot()
        return {
            "commit": commits[0][1] if commits else None,
            "commit_idx": commits[0][0] if commits else None,
            "final": fin,
            "searches": tools.searches,
            "filters": snap["filters"],
        }

    def _run_rest(self, req_id: str, words):
        r = self.client.post("/agent/start", json={"request_id": req_id})
        self.assertEqual(r.status_code, 200, r.text)
        commits = []
        for idx, w in enumerate(words, 1):
            ro = self.client.post(
                "/agent/observe",
                json={"request_id": req_id, "word": w, "word_index": idx, "is_final": False},
            )
            self.assertEqual(ro.status_code, 200, ro.text)
            data = ro.json()
            if data.get("commit"):
                commits.append((idx, data["commit"]))
        rf = self.client.post("/agent/finish", json={"request_id": req_id})
        self.assertEqual(rf.status_code, 200, rf.text)
        fin_data = rf.json()
        filters = {
            k: fin_data["filters"][k]["value"]
            for k in ("category", "colour", "size", "brand", "max_price", "min_price")
            if fin_data["filters"].get(k) is not None
        }
        return {
            "commit": commits[0][1] if commits else None,
            "commit_idx": commits[0][0] if commits else None,
            "final": fin_data["product_id"],
            "searches": fin_data["searches_used"],
            "filters": filters,
        }

    def _run_ws(self, req_id: str, words):
        commits = []
        with self.client.websocket_connect("/agent/stream") as ws:
            ws.send_json({"type": "start", "payload": {"request_id": req_id}})
            ack = ws.receive_json()
            self.assertEqual(ack["type"], "start_ack")
            for idx, w in enumerate(words, 1):
                ws.send_json({
                    "type": "observe",
                    "payload": {"request_id": req_id, "word": w, "word_index": idx},
                })
                msg = ws.receive_json()
                self.assertEqual(msg["type"], "observe", msg)
                c = msg["payload"].get("commit")
                if c:
                    commits.append((idx, c))
            ws.send_json({"type": "finish", "payload": {"request_id": req_id}})
            fin_msg = ws.receive_json()
            self.assertEqual(fin_msg["type"], "finish", fin_msg)
            fin_data = fin_msg["payload"]
        filters = {
            k: fin_data["filters"][k]["value"]
            for k in ("category", "colour", "size", "brand", "max_price", "min_price")
            if fin_data["filters"].get(k) is not None
        }
        return {
            "commit": commits[0][1] if commits else None,
            "commit_idx": commits[0][0] if commits else None,
            "final": fin_data["product_id"],
            "searches": fin_data["searches_used"],
            "filters": filters,
        }

    def test_rest_ws_cli_parity_across_dev_sample(self):
        dev_path = REPO_ROOT / "dev.jsonl"
        rows = [json.loads(line) for line in dev_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        # Pick 12 diverse rows covering early commit, correction, code_mixed, late_constraint, and plain
        selected = []
        seen_tags = set()
        for r in rows:
            tag = tuple(r.get("tags", []))
            if tag not in seen_tags or len(selected) < 12:
                selected.append(r)
                seen_tags.add(tag)
            if len(selected) >= 12:
                break

        for i, row in enumerate(selected):
            with self.subTest(id=row["id"]):
                words = row["words"]
                direct = self._run_direct(f"cli-{i}", words)
                rest = self._run_rest(f"rest-{i}", words)
                ws = self._run_ws(f"ws-{i}", words)
                self.assertEqual(rest, direct, f"REST vs CLI mismatch on {row['id']}")
                self.assertEqual(ws, direct, f"WS vs CLI mismatch on {row['id']}")

    def test_root_product_route_health_and_flat_error_responses(self):
        h = self.client.get("/health")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.json(), {"status": "ok"})

        prod = self.client.get("/products/P0063")
        self.assertEqual(prod.status_code, 200)
        self.assertEqual(prod.json()["product_id"], "P0063")

        missing_prod = self.client.get("/products/P99999")
        self.assertEqual(missing_prod.status_code, 404)
        self.assertEqual(missing_prod.json().get("error_code"), "PRODUCT_NOT_FOUND")
        self.assertIn("detail", missing_prod.json())

        # Duplicate start -> flat 409 ErrorResponse
        self.client.post("/agent/start", json={"request_id": "dup-1"})
        dup = self.client.post("/agent/start", json={"request_id": "dup-1"})
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.json().get("error_code"), "SESSION_EXISTS")

        # Out of order observe -> flat 409 ErrorResponse
        ooo = self.client.post("/agent/observe", json={"request_id": "dup-1", "word": "hello", "word_index": 2})
        self.assertEqual(ooo.status_code, 409)
        self.assertEqual(ooo.json().get("error_code"), "OUT_OF_ORDER_WORD")

        # Finish cleanly -> session remains finished until TTL, returning 409 SESSION_FINISHED
        fin_resp = self.client.post("/agent/finish", json={"request_id": "dup-1"})
        self.assertEqual(fin_resp.status_code, 200)
        after_fin = self.client.post("/agent/observe", json={"request_id": "dup-1", "word": "hi", "word_index": 1})
        self.assertEqual(after_fin.status_code, 409)
        self.assertEqual(after_fin.json().get("error_code"), "SESSION_FINISHED")

        fin_again = self.client.post("/agent/finish", json={"request_id": "dup-1"})
        self.assertEqual(fin_again.status_code, 409)
        self.assertEqual(fin_again.json().get("error_code"), "SESSION_FINISHED")

        # Unknown session -> 404 SESSION_NOT_FOUND
        missing_sess = self.client.post("/agent/observe", json={"request_id": "does-not-exist", "word": "hi", "word_index": 1})
        self.assertEqual(missing_sess.status_code, 404)
        self.assertEqual(missing_sess.json().get("error_code"), "SESSION_NOT_FOUND")

    def test_post_commit_confidence_persists_through_rest(self):
        self.client.post("/agent/start", json={"request_id": "conf-1"})
        words = ["black", "Pacevo", "running", "shoes", "size", "9", "under", "4000", "please", "thanks"]
        obs_resps = []
        for idx, w in enumerate(words, 1):
            r = self.client.post("/agent/observe", json={"request_id": "conf-1", "word": w, "word_index": idx})
            self.assertEqual(r.status_code, 200)
            obs_resps.append(r.json())
        self.assertEqual(obs_resps[8]["commit"], "P0063")
        self.assertGreaterEqual(obs_resps[8]["confidence"], 0.94)
        # Trailing polite word must NOT drop confidence to 0.5
        self.assertGreaterEqual(obs_resps[9]["confidence"], 0.94)
        self.assertIsNotNone(obs_resps[9]["committed_product"])
        fin = self.client.post("/agent/finish", json={"request_id": "conf-1"}).json()
        self.assertEqual(fin["product_id"], "P0063")
        self.assertGreaterEqual(fin["confidence"], 0.94)
        self.assertEqual(fin["searches_used"], 1)

    def test_ws_malformed_json_and_out_of_order(self):
        with self.client.websocket_connect("/agent/stream") as ws:
            ws.send_text("{not-json")
            err = ws.receive_json()
            self.assertEqual(err["type"], "error")
            self.assertEqual(err["payload"]["error_code"], "INVALID_JSON")

            ws.send_json({"type": "start", "payload": {"request_id": "ws-err-1"}})
            self.assertEqual(ws.receive_json()["type"], "start_ack")

            ws.send_json({"type": "observe", "payload": {"request_id": "ws-err-1", "word": "shoes", "word_index": 3}})
            err2 = ws.receive_json()
            self.assertEqual(err2["type"], "error")
            self.assertEqual(err2["payload"]["error_code"], "OUT_OF_ORDER_WORD")

    def test_no_catalogue_search_in_api_routes(self):
        src = (REPO_ROOT / "api" / "routes" / "agent.py").read_text(encoding="utf-8")
        self.assertNotIn("catalogue_search", src)
        self.assertNotIn("search as", src)
        # Ensure product_router is mounted at root, not nested under /agent
        routes_paths = set(app.openapi()["paths"].keys())
        self.assertIn("/products/{product_id}", routes_paths)
        self.assertNotIn("/agent/products/{product_id}", routes_paths)
        contract_path = REPO_ROOT / "shared" / "api_contract.json"
        self.assertTrue(contract_path.is_file())
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        for key in ("StartRequest", "StartResponse", "ObserveRequest", "ObserveResponse", "FinishRequest", "FinishResponse", "ErrorResponse"):
            self.assertIn(key, contract["schemas"])


if __name__ == "__main__":
    unittest.main()
