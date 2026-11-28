"""Stateful FastAPI routes wiring the exact core Agent without uncounted lookup overrides."""

import asyncio
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from agent.agent import Agent
from api.schemas import (
    ErrorResponse,
    FilterState as SchemaFilterState,
    FilterValue as SchemaFilterValue,
    FinishRequest,
    FinishResponse,
    ObserveRequest,
    ObserveResponse,
    ProductSummary,
    StartRequest,
    StartResponse,
)
from api.session_manager import AgentSession, SessionManager
from evaluate import Tools
from search import load_catalogue

router = APIRouter(prefix="/agent", tags=["agent"])
product_router = APIRouter(tags=["products"])
_session_manager = SessionManager(ttl_seconds=600)

# Metadata index ONLY for GET /products/{product_id}; never queried during observe/finish
_CATALOGUE_PRODUCTS: Dict[str, dict] = {
    p["product_id"]: p for p in load_catalogue()
}


def cleanup_expired_sessions() -> None:
    """Purge idle sessions past TTL."""
    _session_manager.cleanup()


def _error_exc(status_code: int, error_code: str, detail: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=ErrorResponse(error_code=error_code, detail=detail).model_dump(),
    )


def _to_product_summary(p: dict) -> ProductSummary:
    return ProductSummary(
        product_id=str(p["product_id"]),
        title=str(p.get("title", "")),
        brand=str(p.get("brand", "")),
        category=str(p.get("category", "")),
        colour=str(p.get("colour", "")),
        size=str(p.get("size", "")),
        price=int(p.get("price", 0)),
    )


def _to_schema_filters_from_snapshot(snap: Dict[str, Any]) -> SchemaFilterState:
    schema_state = SchemaFilterState()
    detail = snap.get("filters_detail", {})
    for slot in ("category", "colour", "size", "brand", "max_price", "min_price"):
        fv = detail.get(slot)
        if fv is not None:
            setattr(
                schema_state,
                slot,
                SchemaFilterValue(
                    value=fv["value"],
                    confidence=fv["confidence"],
                    word_index=fv["word_index"],
                    provenance=list(fv["provenance"]),
                ),
            )
    schema_state.residual_tokens = list(snap.get("residual_tokens", []))
    schema_state.version = int(snap.get("version", 0))
    return schema_state


def _create_session(request_id: str) -> AgentSession:
    if not request_id:
        raise _error_exc(422, "INVALID_REQUEST_ID", "request_id must be non-empty")
    tools = Tools()
    agent = Agent(tools)
    agent.start(request_id)
    try:
        return _session_manager.create(request_id=request_id, agent=agent)
    except ValueError:
        raise _error_exc(409, "SESSION_EXISTS", f"Session '{request_id}' already exists")


def _get_active_session(request_id: str) -> AgentSession:
    _session_manager.cleanup()
    session = _session_manager.get(request_id)
    if session is None:
        raise _error_exc(404, "SESSION_NOT_FOUND", f"Session '{request_id}' not found")
    if session.finished:
        raise _error_exc(409, "SESSION_FINISHED", f"Session '{request_id}' already finished")
    return session


async def _step_observe(session: AgentSession, word: str, word_index: int) -> ObserveResponse:
    async with session.lock:
        if session.finished:
            raise _error_exc(409, "SESSION_FINISHED", f"Session '{session.request_id}' already finished")
        if word_index != session.last_word_index + 1:
            raise _error_exc(
                409,
                "OUT_OF_ORDER_WORD",
                f"Expected word_index {session.last_word_index + 1}, got {word_index}",
            )
        session.last_word_index = word_index
        await asyncio.to_thread(session.agent.observe, word)
        snap = session.agent.get_state_snapshot()

        committed_summary: Optional[ProductSummary] = None
        if snap["committed_product"]:
            committed_summary = _to_product_summary(snap["committed_product"])

        top_candidates: List[ProductSummary] = [
            _to_product_summary(p) for p in snap["top_candidates"][:3]
        ]

        return ObserveResponse(
            commit=snap["commit"],
            committed_product=committed_summary,
            top_candidates=top_candidates,
            filters=_to_schema_filters_from_snapshot(snap),
            confidence=snap["confidence"],
            searches_used=snap["searches_used"],
            searches_remaining=snap["searches_remaining"],
            reason=snap["reason"],
        )


async def _step_finish(session: AgentSession) -> FinishResponse:
    async with session.lock:
        if session.finished:
            raise _error_exc(409, "SESSION_FINISHED", f"Session '{session.request_id}' already finished")
        product_id = await asyncio.to_thread(session.agent.finish)
        snap = session.agent.get_state_snapshot()
        session.finished = True
        session.last_active = time.time()

        product_summary: Optional[ProductSummary] = None
        if product_id:
            if snap.get("final_product") and snap["final_product"].get("product_id") == product_id:
                product_summary = _to_product_summary(snap["final_product"])
            else:
                for item in snap["top_candidates"]:
                    if item.get("product_id") == product_id:
                        product_summary = _to_product_summary(item)
                        break
            if product_summary is None and product_id in _CATALOGUE_PRODUCTS:
                product_summary = _to_product_summary(_CATALOGUE_PRODUCTS[product_id])

        top_candidates: List[ProductSummary] = [
            _to_product_summary(p) for p in snap["top_candidates"][:5]
        ]

        return FinishResponse(
            product_id=product_id,
            product=product_summary,
            top_candidates=top_candidates,
            filters=_to_schema_filters_from_snapshot(snap),
            confidence=snap["confidence"] if product_id else 0.0,
            searches_used=snap["searches_used"],
            reason=snap["reason"],
        )


@router.post("/start", response_model=StartResponse, responses={409: {"model": ErrorResponse}})
async def start(req: StartRequest):
    """Create a new agent session for the given request_id."""
    _session_manager.cleanup()
    _create_session(req.request_id)
    return StartResponse(request_id=req.request_id)


@router.post(
    "/observe",
    response_model=ObserveResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def observe(req: ObserveRequest):
    """Process a streaming word observation with strict lock, ordering guard, and agent parity."""
    session = _get_active_session(req.request_id)
    resp = await _step_observe(session, req.word, req.word_index)
    return resp


@router.post(
    "/finish",
    response_model=FinishResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def finish(req: FinishRequest):
    """Finish the session and return the final predicted product."""
    session = _get_active_session(req.request_id)
    return await _step_finish(session)


@router.websocket("/stream")
async def websocket_stream(websocket: WebSocket):
    """WebSocket streaming endpoint sharing identical Agent execution semantics with REST & CLI."""
    await websocket.accept()
    active_session_ids: set[str] = set()

    async def _send_ws_error(error_code: str, detail: str) -> None:
        await websocket.send_json({
            "type": "error",
            "payload": ErrorResponse(error_code=error_code, detail=detail).model_dump(),
        })

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                await _send_ws_error("INVALID_JSON", f"Malformed JSON payload: {exc}")
                continue

            if not isinstance(data, dict):
                await _send_ws_error("INVALID_MESSAGE", "Expected JSON object frame")
                continue

            msg_type = data.get("type")
            payload = data.get("payload") or {}
            if not isinstance(payload, dict):
                await _send_ws_error("INVALID_PAYLOAD", "Expected object in payload field")
                continue

            if msg_type == "start":
                req_id = str(payload.get("request_id") or "").strip()
                try:
                    _create_session(req_id)
                except HTTPException as exc:
                    err = exc.detail if isinstance(exc.detail, dict) else {"error_code": "START_FAILED", "detail": str(exc.detail)}
                    await _send_ws_error(err["error_code"], err["detail"])
                    continue
                active_session_ids.add(req_id)
                await websocket.send_json({
                    "type": "start_ack",
                    "payload": StartResponse(request_id=req_id).model_dump(),
                })

            elif msg_type == "observe":
                req_id = str(payload.get("request_id") or "").strip()
                try:
                    session = _get_active_session(req_id)
                    word = str(payload.get("word") or "")
                    raw_idx = payload.get("word_index")
                    word_index = int(raw_idx) if raw_idx is not None else (session.last_word_index + 1)
                    resp = await _step_observe(session, word, word_index)
                except HTTPException as exc:
                    err = exc.detail if isinstance(exc.detail, dict) else {"error_code": "OBSERVE_FAILED", "detail": str(exc.detail)}
                    await _send_ws_error(err["error_code"], err["detail"])
                    continue
                except (TypeError, ValueError) as exc:
                    await _send_ws_error("INVALID_WORD_INDEX", str(exc))
                    continue

                await websocket.send_json({
                    "type": "observe",
                    "payload": resp.model_dump(),
                })

            elif msg_type == "finish":
                req_id = str(payload.get("request_id") or "").strip()
                try:
                    session = _get_active_session(req_id)
                    resp = await _step_finish(session)
                except HTTPException as exc:
                    err = exc.detail if isinstance(exc.detail, dict) else {"error_code": "FINISH_FAILED", "detail": str(exc.detail)}
                    await _send_ws_error(err["error_code"], err["detail"])
                    continue

                active_session_ids.discard(req_id)
                await websocket.send_json({
                    "type": "finish",
                    "payload": resp.model_dump(),
                })

            else:
                await _send_ws_error("UNKNOWN_MESSAGE_TYPE", f"Unsupported message type: {msg_type!r}")
    except WebSocketDisconnect:
        pass
    finally:
        for req_id in list(active_session_ids):
            _session_manager.remove(req_id)


@product_router.get(
    "/products/{product_id}",
    response_model=ProductSummary,
    responses={404: {"model": ErrorResponse}},
)
async def get_product(product_id: str):
    """Look up product details by ID at root /products/{product_id}."""
    p = _CATALOGUE_PRODUCTS.get(product_id)
    if p is None:
        raise _error_exc(404, "PRODUCT_NOT_FOUND", f"Product '{product_id}' not found in catalogue")
    return _to_product_summary(p)
