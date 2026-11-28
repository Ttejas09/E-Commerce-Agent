"""Stdlib HTTP client for Rezolve Labs Managed Knowledge & Product Discovery API."""

from dataclasses import dataclass, field
import http.client
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional
import urllib.parse
import uuid


DEFAULT_API_BASE = "https://api.rezolvelabs.com/api/v1"


class RezolveError(RuntimeError):
    """Raised when a Rezolve API call is misconfigured, rejected, or fails."""


@dataclass
class RezolveResult:
    """Normalized response envelope from POST /product-discovery/search."""

    hits: List[Dict[str, Any]] = field(default_factory=list)
    hit_count: int = 0
    has_more: bool = False
    unique_match: bool = False
    latency_ms: float = 0.0
    raw: Dict[str, Any] = field(default_factory=dict)


def translate_filters_to_rezolve(filters: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Map internal FilterState dict keys to Rezolve product discovery filter syntax."""
    if not filters:
        return {}
    out: Dict[str, Any] = {}
    for key in ("category", "colour", "size", "brand"):
        val = filters.get(key)
        if val is not None and val != "":
            out[key] = str(val)
    max_p = filters.get("max_price")
    if max_p is not None and max_p != "":
        out["price_lte"] = int(max_p)
    min_p = filters.get("min_price")
    if min_p is not None and min_p != "":
        out["price_gte"] = int(min_p)
    return out


def normalize_rezolve_hit(item: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a Rezolve result item into the local catalogue product dict shape."""
    merged: Dict[str, Any] = {}
    for container_key in ("metadata", "fields", "attributes", "product"):
        nested = item.get(container_key)
        if isinstance(nested, dict):
            merged.update(nested)
    merged.update(item)

    pid = merged.get("product_id") or merged.get("id") or ""
    out: Dict[str, Any] = {
        "product_id": str(pid),
        "title": str(merged.get("title") or merged.get("name") or ""),
        "brand": str(merged.get("brand") or ""),
        "category": str(merged.get("category") or ""),
        "colour": str(merged.get("colour") or merged.get("color") or ""),
        "size": str(merged.get("size") or ""),
    }
    raw_price = merged.get("price")
    if raw_price is not None and raw_price != "":
        try:
            out["price"] = int(float(raw_price))
        except (TypeError, ValueError):
            out["price"] = raw_price
    else:
        out["price"] = 0
    for extra_key in ("description", "score"):
        if extra_key in merged:
            out[extra_key] = merged[extra_key]
    return out


class RezolveClient:
    """Thread-safe keep-alive Rezolve API client with timeout and circuit breaker."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        kb_id: Optional[str] = None,
        api_base: Optional[str] = None,
        timeout: Optional[float] = None,
        breaker_threshold: int = 3,
        breaker_cooldown_s: float = 30.0,
    ):
        self.api_key = (api_key if api_key is not None else os.getenv("REZOLVE_API_KEY", "")).strip()
        self.kb_id = (kb_id if kb_id is not None else os.getenv("REZOLVE_KB_ID", "")).strip()
        raw_base = (api_base or os.getenv("REZOLVE_API_BASE") or DEFAULT_API_BASE).strip()
        self.api_base = raw_base.rstrip("/")
        if timeout is None:
            env_t = os.getenv("REZOLVE_TIMEOUT", "1.5").strip()
            try:
                timeout = float(env_t)
            except ValueError:
                timeout = 1.5
        self.timeout = max(0.05, float(timeout))
        self.breaker_threshold = max(1, int(breaker_threshold))
        self.breaker_cooldown_s = max(0.5, float(breaker_cooldown_s))

        parsed = urllib.parse.urlparse(self.api_base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Invalid REZOLVE_API_BASE: {self.api_base!r}")
        self._scheme = parsed.scheme
        self._host = parsed.hostname or ""
        self._port = parsed.port or (443 if self._scheme == "https" else 80)
        self._base_path = parsed.path.rstrip("/")

        self._lock = threading.Lock()
        self._conn: Optional[http.client.HTTPConnection] = None
        self._consecutive_failures = 0
        self._breaker_open_until = 0.0

    @classmethod
    def from_env(cls) -> "RezolveClient":
        """Construct a client configured purely from environment variables."""
        return cls()

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key)

    @property
    def enabled(self) -> bool:
        """True only when both API key and knowledge base ID are configured."""
        return bool(self.api_key and self.kb_id)

    def is_circuit_open(self) -> bool:
        with self._lock:
            return time.monotonic() < self._breaker_open_until

    def reset_breaker(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._breaker_open_until = 0.0

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def _get_conn_locked(self) -> http.client.HTTPConnection:
        if self._conn is None:
            if self._scheme == "https":
                self._conn = http.client.HTTPSConnection(self._host, self._port, timeout=self.timeout)
            else:
                self._conn = http.client.HTTPConnection(self._host, self._port, timeout=self.timeout)
        return self._conn

    def _record_success_locked(self) -> None:
        self._consecutive_failures = 0
        self._breaker_open_until = 0.0

    def _record_failure_locked(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.breaker_threshold:
            self._breaker_open_until = time.monotonic() + self.breaker_cooldown_s

    def _request_raw(
        self,
        method: str,
        endpoint_path: str,
        body: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        reconnect_once: bool = True,
        require_kb: bool = False,
        on_upstream_attempt: Any = None,
    ) -> Dict[str, Any]:
        if not self.api_key:
            raise RezolveError("REZOLVE_API_KEY is not set")
        if require_kb and not self.kb_id:
            raise RezolveError("REZOLVE_KB_ID is not set")

        full_path = f"{self._base_path}{endpoint_path}" if endpoint_path.startswith("/") else f"{self._base_path}/{endpoint_path}"
        req_headers = {
            "X-API-KEY": self.api_key,
            "Accept": "application/json",
            "Connection": "keep-alive",
        }
        if headers:
            req_headers.update(headers)

        with self._lock:
            if time.monotonic() < self._breaker_open_until:
                raise RezolveError("Rezolve circuit breaker open")

            last_exc: Optional[Exception] = None
            attempts = 2 if reconnect_once else 1
            for attempt in range(attempts):
                conn = self._get_conn_locked()
                silent_retry = False
                try:
                    conn.request(method, full_path, body=body, headers=req_headers)
                    resp = conn.getresponse()
                    raw_bytes = resp.read()
                    status = resp.status
                    if status >= 500 or status in (401, 403, 429):
                        self._record_failure_locked()
                        msg = raw_bytes.decode("utf-8", errors="replace")[:300]
                        raise RezolveError(f"Rezolve HTTP {status}: {msg}")
                    if status >= 400:
                        msg = raw_bytes.decode("utf-8", errors="replace")[:300]
                        raise RezolveError(f"Rezolve HTTP {status}: {msg}")
                    self._record_success_locked()
                    if not raw_bytes:
                        return {}
                    return json.loads(raw_bytes.decode("utf-8"))
                except (http.client.RemoteDisconnected, ConnectionResetError) as exc:
                    last_exc = exc
                    try:
                        conn.close()
                    except Exception:
                        pass
                    self._conn = None
                    if attempt + 1 < attempts:
                        silent_retry = True
                        continue
                    self._record_failure_locked()
                    raise RezolveError(f"Rezolve connection failure: {exc}") from exc
                except RezolveError:
                    raise
                except Exception as exc:
                    last_exc = exc
                    try:
                        conn.close()
                    except Exception:
                        pass
                    self._conn = None
                    self._record_failure_locked()
                    raise RezolveError(f"Rezolve transport error: {exc}") from exc
                finally:
                    if not silent_retry and on_upstream_attempt is not None:
                        on_upstream_attempt()

            self._record_failure_locked()
            raise RezolveError(f"Rezolve request failed: {last_exc}")

    def search(
        self,
        query: str = "",
        filters: Optional[Dict[str, Any]] = None,
        limit: int = 10,
        tools: Any = None,
        kb_id: Optional[str] = None,
    ) -> RezolveResult:
        """Execute POST /product-discovery/search, counting once per real upstream HTTP attempt."""
        active_kb = (kb_id or self.kb_id).strip()
        if not self.api_key or not active_kb:
            raise RezolveError("Rezolve client requires REZOLVE_API_KEY and REZOLVE_KB_ID")
        if self.is_circuit_open():
            raise RezolveError("Rezolve circuit breaker open")

        payload = {
            "knowledgeBaseId": active_kb,
            "query": query or "",
            "filters": translate_filters_to_rezolve(filters),
            "limit": int(limit),
        }
        body = json.dumps(payload).encode("utf-8")

        record_hook = (
            (lambda: tools.record_search(1))
            if (tools is not None and hasattr(tools, "record_search"))
            else None
        )

        t0 = time.perf_counter()
        raw = self._request_raw(
            "POST",
            "/product-discovery/search",
            body=body,
            headers={"Content-Type": "application/json"},
            reconnect_once=True,
            on_upstream_attempt=record_hook,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        envelope = raw.get("data") if isinstance(raw.get("data"), dict) else raw
        raw_results = envelope.get("results")
        if raw_results is None and isinstance(envelope.get("hits"), list):
            raw_results = envelope.get("hits")
        if raw_results is None:
            raw_results = []
        hits = [normalize_rezolve_hit(item) for item in raw_results if isinstance(item, dict)]

        raw_hit_count = envelope.get("hitCount")
        hit_count = int(raw_hit_count) if raw_hit_count is not None else len(hits)
        has_more = bool(envelope.get("hasMore", False))
        unique_match = (hit_count == 1 and not has_more and len(hits) >= 1)

        return RezolveResult(
            hits=hits,
            hit_count=hit_count,
            has_more=has_more,
            unique_match=unique_match,
            latency_ms=elapsed_ms,
            raw=raw,
        )

    def create_knowledge_base(self, name: str = "PS1 catalogue") -> str:
        """Create a managed Knowledge Base and return its ID."""
        body = json.dumps({"name": name}).encode("utf-8")
        raw = self._request_raw(
            "POST",
            "/developer-platform/knowledge-bases",
            body=body,
            headers={"Content-Type": "application/json"},
        )
        data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
        kb_id = str(data.get("id") or "")
        if not kb_id:
            raise RezolveError(f"Unexpected create_knowledge_base response: {raw}")
        self.kb_id = kb_id
        return kb_id

    def upload_document(self, kb_id: str, file_path: Path) -> str:
        """Upload catalogue CSV via multipart/form-data and return the document ID."""
        boundary = f"----AntigravityBoundary{uuid.uuid4().hex}"
        content = Path(file_path).read_bytes()
        filename = Path(file_path).name
        parts = [
            f"--{boundary}\r\n".encode("ascii"),
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"),
            b"Content-Type: text/csv\r\n\r\n",
            content,
            f"\r\n--{boundary}--\r\n".encode("ascii"),
        ]
        body = b"".join(parts)
        raw = self._request_raw(
            "POST",
            f"/developer-platform/knowledge-bases/{urllib.parse.quote(kb_id)}/documents",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            reconnect_once=False,
        )
        data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
        doc_id = str(data.get("id") or "")
        if not doc_id:
            raise RezolveError(f"Unexpected upload_document response: {raw}")
        return doc_id

    def get_document_status(self, kb_id: str, doc_id: str) -> Dict[str, Any]:
        """Fetch document indexing status and availableFilters metadata."""
        raw = self._request_raw(
            "GET",
            f"/developer-platform/knowledge-bases/{urllib.parse.quote(kb_id)}/documents/{urllib.parse.quote(doc_id)}",
        )
        return raw.get("data") if isinstance(raw.get("data"), dict) else raw

    def wait_until_ready(
        self,
        kb_id: str,
        doc_id: str,
        timeout_s: float = 120.0,
        poll_interval_s: float = 2.0,
    ) -> Dict[str, Any]:
        """Poll document status until status == 'ready' or raise on error/timeout."""
        deadline = time.monotonic() + timeout_s
        while True:
            info = self.get_document_status(kb_id, doc_id)
            status = str(info.get("status") or "").lower()
            if status == "ready":
                return info
            if status in ("failed", "error"):
                raise RezolveError(f"Document ingestion failed: {info}")
            if time.monotonic() >= deadline:
                raise RezolveError(f"Timed out waiting for document {doc_id} (last status: {status!r})")
            time.sleep(poll_interval_s)
