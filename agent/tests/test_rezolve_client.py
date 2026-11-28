"""Mocked HTTP tests for stdlib RezolveClient, filter translation, accounting, and circuit breaker."""

import http.server
import json
from pathlib import Path
import tempfile
import threading
import unittest

from agent.agent import Agent
from agent.rezolve_client import (
    RezolveClient,
    RezolveError,
    normalize_rezolve_hit,
    translate_filters_to_rezolve,
)


class _CountingMockTools:
    def __init__(self, fallback_hits=None):
        self.searches = 0
        self.fallback_calls = 0
        self._fallback_hits = fallback_hits or [{"product_id": "P0063", "title": "Local Shoe", "price": 3599}]

    def search(self, query="", filters=None, k=10):
        self.searches += 1
        self.fallback_calls += 1
        return list(self._fallback_hits)

    def record_search(self, n: int = 1) -> None:
        self.searches += n


class _FakeTools:
    def __init__(self):
        self.searches = 0

    def record_search(self, n: int = 1) -> None:
        self.searches += n


class _MockRezolveState:
    def __init__(self):
        self.requests = []
        self.search_status = 200
        self.drop_next_search = False
        self.search_payload = {
            "data": {
                "hitCount": 1,
                "hasMore": False,
                "results": [
                    {
                        "id": "P0063",
                        "metadata": {
                            "title": "Pacevo Runner Black",
                            "brand": "Pacevo",
                            "category": "running shoes",
                            "colour": "black",
                            "size": "9",
                            "price": "3599",
                        },
                    }
                ],
            }
        }
        self.doc_polls = 0


def _make_handler(state: _MockRezolveState):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            return

        def _send_json(self, code: int, obj: dict):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length else b""
            state.requests.append(("POST", self.path, dict(self.headers), body))

            if self.path.endswith("/product-discovery/search"):
                if state.drop_next_search:
                    state.drop_next_search = False
                    self.close_connection = True
                    return
                self._send_json(state.search_status, state.search_payload)
                return
            if self.path.endswith("/developer-platform/knowledge-bases"):
                self._send_json(201, {"data": {"id": "kb-123"}})
                return
            if self.path.endswith("/documents"):
                self._send_json(201, {"data": {"id": "doc-456"}})
                return
            self._send_json(404, {"error": "unknown post endpoint"})

        def do_GET(self):
            state.requests.append(("GET", self.path, dict(self.headers), b""))
            if "/documents/" in self.path:
                state.doc_polls += 1
                status = "processing" if state.doc_polls == 1 else "ready"
                self._send_json(200, {"data": {"id": "doc-456", "status": status, "availableFilters": ["category", "price"]}})
                return
            self._send_json(404, {"error": "unknown get endpoint"})

    return Handler


class TestRezolveClient(unittest.TestCase):
    def setUp(self):
        self.state = _MockRezolveState()
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.port}/api/v1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_filter_translation_and_hit_normalization(self):
        flt = translate_filters_to_rezolve(
            {
                "category": "running shoes",
                "colour": "black",
                "size": "9",
                "brand": "Pacevo",
                "max_price": 4000,
                "min_price": 1200,
            }
        )
        self.assertEqual(
            flt,
            {
                "category": "running shoes",
                "colour": "black",
                "size": "9",
                "brand": "Pacevo",
                "price_lte": 4000,
                "price_gte": 1200,
            },
        )
        norm = normalize_rezolve_hit({"id": "P0001", "metadata": {"price": "2499", "title": "Shoe"}})
        self.assertEqual(norm["product_id"], "P0001")
        self.assertEqual(norm["price"], 2499)

    def test_search_records_count_and_respects_has_more(self):
        tools = _FakeTools()
        client = RezolveClient(api_key="test-key", kb_id="kb-123", api_base=self.base_url, timeout=1.0)
        try:
            res = client.search(
                query="black running shoes",
                filters={"category": "running shoes", "max_price": 4000, "min_price": 1000},
                limit=5,
                tools=tools,
            )
            self.assertEqual(tools.searches, 1)
            self.assertTrue(res.unique_match)
            self.assertEqual(res.hits[0]["product_id"], "P0063")
            _, path, hdrs, raw_body = self.state.requests[-1]
            self.assertEqual(path, "/api/v1/product-discovery/search")
            self.assertEqual(hdrs.get("X-API-KEY"), "test-key")
            sent = json.loads(raw_body.decode("utf-8"))
            self.assertEqual(sent["knowledgeBaseId"], "kb-123")
            self.assertEqual(sent["filters"]["price_lte"], 4000)
            self.assertEqual(sent["filters"]["price_gte"], 1000)

            # hitCount=1 with hasMore=True must NOT mark unique_match
            self.state.search_payload = {
                "hitCount": 1,
                "hasMore": True,
                "results": [{"id": "P0063", "price": 3599}],
            }
            res2 = client.search("shoes", {"category": "running shoes"}, tools=tools)
            self.assertEqual(tools.searches, 2)
            self.assertFalse(res2.unique_match)
        finally:
            client.close()

    def test_circuit_breaker_opens_and_avoids_accounting_when_open(self):
        tools = _FakeTools()
        self.state.search_status = 500
        self.state.search_payload = {"error": "boom"}
        client = RezolveClient(
            api_key="test-key",
            kb_id="kb-123",
            api_base=self.base_url,
            timeout=1.0,
            breaker_threshold=2,
            breaker_cooldown_s=10.0,
        )
        try:
            with self.assertRaises(RezolveError):
                client.search("shoes", {}, tools=tools)
            with self.assertRaises(RezolveError):
                client.search("shoes", {}, tools=tools)
            self.assertEqual(tools.searches, 2)
            self.assertTrue(client.is_circuit_open())

            # Next call fails immediately via open breaker without issuing HTTP request or counting
            req_before = len(self.state.requests)
            with self.assertRaises(RezolveError):
                client.search("shoes", {}, tools=tools)
            self.assertEqual(len(self.state.requests), req_before)
            self.assertEqual(tools.searches, 2)
        finally:
            client.close()

    def test_kb_setup_flow(self):
        client = RezolveClient(api_key="test-key", api_base=self.base_url, timeout=1.0)
        try:
            kb_id = client.create_knowledge_base("PS1 catalogue")
            self.assertEqual(kb_id, "kb-123")
            with tempfile.NamedTemporaryFile("w", suffix=".csv") as tmp:
                tmp.write("product_id,title\nP0001,Test\n")
                tmp.flush()
                doc_id = client.upload_document(kb_id, Path(tmp.name))
            self.assertEqual(doc_id, "doc-456")
            info = client.wait_until_ready(kb_id, doc_id, timeout_s=5.0, poll_interval_s=0.01)
            self.assertEqual(info["status"], "ready")
        finally:
            client.close()

    def test_keepalive_reconnect_avoids_phantom_credit(self):
        tools = _FakeTools()
        client = RezolveClient(api_key="k", kb_id="kb", api_base=self.base_url, timeout=1.0)
        try:
            res1 = client.search("shoes", {"category": "running shoes"}, tools=tools)
            self.assertEqual(tools.searches, 1)
            self.assertEqual(res1.hits[0]["product_id"], "P0063")

            # Simulate idle server closing keep-alive socket before answering second query
            self.state.drop_next_search = True
            res2 = client.search("shoes", {"category": "running shoes"}, tools=tools)
            self.assertEqual(res2.hits[0]["product_id"], "P0063")
            # Reconnect succeeds with exactly 1 credit spent for query #2 (no phantom credit!)
            self.assertEqual(tools.searches, 2)
        finally:
            client.close()

    def test_agent_primary_rezolve_has_more_and_breaker_fallback(self):
        # 1. When hitCount=1 and hasMore=True, Agent in primary mode must NOT commit early
        self.state.search_payload = {
            "data": {
                "hitCount": 1,
                "hasMore": True,
                "results": [{"id": "P0063", "metadata": {"title": "Pacevo Shoe", "category": "running shoes", "colour": "black", "size": "9", "price": "3599"}}],
            }
        }
        client = RezolveClient(api_key="k", kb_id="kb", api_base=self.base_url, timeout=1.0, breaker_threshold=2)
        tools = _CountingMockTools()
        try:
            agent = Agent(tools, rezolve_client=client, rezolve_mode="primary")
            agent.start("rez-agent-1")
            commits = []
            for w in ["black", "Pacevo", "running", "shoes", "size", "9", "please"]:
                out = agent.observe(w)
                if out and out.get("commit"):
                    commits.append(out["commit"])
            self.assertEqual(commits, [])
            fin = agent.finish()
            self.assertEqual(fin, "P0063")
            self.assertGreaterEqual(tools.searches, 1)
            self.assertEqual(tools.fallback_calls, 0)

            # 2. Default 'hybrid' mode routes categorized queries locally, vague/no-category to Rezolve,
            #    and keeps SearchController.searches_used synced with tools.searches even on 500 failover.
            req_before = len(self.state.requests)
            tools_h = _CountingMockTools()
            agent_h = Agent(tools_h, rezolve_client=client)
            self.assertEqual(agent_h.search_ctrl.rezolve_mode, "hybrid")
            agent_h.start("rez-hybrid-cat")
            for w in ["black", "Pacevo", "running", "shoes", "size", "9", "please"]:
                agent_h.observe(w)
            self.assertEqual(agent_h.finish(), "P0063")
            self.assertEqual(len(self.state.requests), req_before)  # categorized stayed local

            # Vague no-category query hits Rezolve under hybrid, then syncs failover delta on 500
            self.state.search_status = 500
            self.state.search_payload = {"error": "down"}
            tools2 = _CountingMockTools(fallback_hits=[])
            agent2 = Agent(tools2, rezolve_client=client)
            agent2.start("rez-hybrid-failover")
            for w in ["cozy", "wrist", "minimalist"]:
                agent2.observe(w)
            agent2.finish()
            self.assertEqual(agent2.search_ctrl.searches_used, tools2.searches)
            self.assertGreaterEqual(tools2.fallback_calls, 1)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
