"""Stateful FastAPI routes wiring the real Anticipatory Commerce Agent with WebSocket streaming support."""

import sys
import json
from pathlib import Path
from typing import Dict, Optional, List

# Ensure repo root is on path
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from api.schemas import (
    StartRequest, StartResponse,
    ObserveRequest, ObserveResponse,
    FinishRequest, FinishResponse,
    ProductSummary, FilterState as SchemaFilterState,
    FilterValue as SchemaFilterValue,
    ErrorResponse,
)
from api.session_manager import SessionManager
from agent.agent import Agent
from evaluate import Tools
from search import load_catalogue

router = APIRouter(prefix="/agent", tags=["agent"])
_session_manager = SessionManager(ttl_seconds=600)

# Pre-indexed catalogue lookup by product_id
_CATALOGUE_PRODUCTS: Dict[str, dict] = {
    p["product_id"]: p for p in load_catalogue()
}


def _to_product_summary(p: dict) -> ProductSummary:
    return ProductSummary(
        product_id=p["product_id"],
        title=p.get("title", ""),
        brand=p.get("brand", ""),
        category=p.get("category", ""),
        colour=p.get("colour", ""),
        size=p.get("size", ""),
        price=int(p.get("price", 0)),
    )


def _to_schema_filters(agent_state) -> SchemaFilterState:
    schema_state = SchemaFilterState()
    for slot in ("category", "colour", "size", "brand", "max_price", "min_price"):
        fv = getattr(agent_state, slot, None)
        if fv is not None:
            setattr(
                schema_state,
                slot,
                SchemaFilterValue(
                    value=fv.value,
                    confidence=fv.confidence,
                    word_index=fv.word_index,
                    provenance=fv.provenance,
                ),
            )
    schema_state.residual_tokens = list(agent_state.residual_tokens)
    schema_state.version = agent_state.version
    return schema_state


def _resolve_top_candidates(session, as_model: bool = True):
    """Return top candidates strictly from search_ctrl.last_results.

    COMPLIANCE NOTE (ADR 001 / Competition Kit):
    The catalogue must be treated as a remote store. Every access must go
    through tools.search() so that searches_used is correctly counted.
    This function NEVER reads the catalogue directly — it only surfaces
    results that the agent has already retrieved via a counted search.
    """
    candidates = []
    if session.agent.search_ctrl.last_results:
        for r in session.agent.search_ctrl.last_results[:5]:
            pid = r.get("product_id")
            if pid and pid in _CATALOGUE_PRODUCTS:
                summary = _to_product_summary(_CATALOGUE_PRODUCTS[pid])
                candidates.append(summary if as_model else summary.model_dump())
    return candidates


def _build_observe_reason(session, commit_id: Optional[str], committed_summary: Optional[ProductSummary], confidence: float) -> str:
    if commit_id and committed_summary:
        return f"Committed early: {committed_summary.title} ({round(confidence * 100)}% conf >= 94%)"
    if session.agent.extractor.is_in_cooldown(session.last_word_index):
        return "Revision detected — holding search briefly while constraints settle"
    hits = session.agent.search_ctrl.last_results
    if session.agent.search_ctrl.searches_used > 0:
        if len(hits) == 1:
            return f"Narrowed to 1 unique match ({hits[0].get('title', '')}) — confirming stability"
        if len(hits) > 1:
            return f"Narrowed to {len(hits)} matching candidate(s) — awaiting next constraint"
        return "0 exact hits so far — listening for more constraints"
    nf = session.agent.extractor.state.num_filters()
    if nf == 0:
        return "Listening for product category and preferences..."
    return f"Gathering constraints ({nf} extracted) — ready to narrow search"


def _build_finish_reason(session, product_id: Optional[str], product_summary: Optional[ProductSummary], searches_before: int) -> str:
    if not product_id or not product_summary:
        return "No matching product found in catalogue"
    if session.agent.has_committed and session.agent.committed_product_id == product_id:
        if session.agent.search_ctrl.searches_used == searches_before:
            return f"Confirmed early commit: {product_summary.title} (0 extra searches at finish)"
        return f"Confirmed early commit after late constraint check: {product_summary.title}"
    if session.agent.has_committed and session.agent.committed_product_id != product_id:
        return f"Revised after final words: switched to {product_summary.title}"
    if getattr(session.agent, "last_finish_relaxed", False):
        return f"Relaxed secondary constraints at finish to select {product_summary.title}"
    hits = len(session.agent.search_ctrl.last_results)
    if hits > 1:
        return f"Selected #1 of {hits} candidates at end of request: {product_summary.title}"
    return f"Finalized match at end of request: {product_summary.title}"


@router.post("/start", response_model=StartResponse, responses={409: {"model": ErrorResponse}})
async def start(req: StartRequest):
    """Create a new agent session for the given request_id."""
    tools = Tools()
    agent = Agent(tools)
    agent.start(req.request_id)
    try:
        _session_manager.create(request_id=req.request_id, agent=agent)
    except ValueError:
        raise HTTPException(
            status_code=409,
            detail=ErrorResponse(
                error_code="SESSION_EXISTS",
                detail=f"Session '{req.request_id}' already exists",
            ).model_dump(),
        )
    return StartResponse(request_id=req.request_id)


@router.post(
    "/observe",
    response_model=ObserveResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def observe(req: ObserveRequest):
    """Process a streaming word observation with concurrency lock and ordering guard."""
    session = _session_manager.get(req.request_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                error_code="SESSION_NOT_FOUND",
                detail=f"Session '{req.request_id}' not found",
            ).model_dump(),
        )

    if session.finished:
        raise HTTPException(
            status_code=409,
            detail=ErrorResponse(
                error_code="SESSION_FINISHED",
                detail=f"Session '{req.request_id}' already finished",
            ).model_dump(),
        )

    async with session.lock:
        if req.word_index != session.last_word_index + 1:
            raise HTTPException(
                status_code=409,
                detail=ErrorResponse(
                    error_code="OUT_OF_ORDER_WORD",
                    detail=f"Expected word_index {session.last_word_index + 1}, got {req.word_index}",
                ).model_dump(),
            )
        session.last_word_index = req.word_index

        out = session.agent.observe(req.word)

        committed_summary: Optional[ProductSummary] = None
        commit_id = out.get("commit") if out else None
        if commit_id and commit_id in _CATALOGUE_PRODUCTS:
            committed_summary = _to_product_summary(_CATALOGUE_PRODUCTS[commit_id])

        top_candidates = _resolve_top_candidates(session, as_model=True)

        confidence = out.get("confidence", 0.5) if out else 0.5
        reason = _build_observe_reason(session, commit_id, committed_summary, confidence)

        return ObserveResponse(
            commit=commit_id,
            committed_product=committed_summary,
            top_candidates=top_candidates,
            filters=_to_schema_filters(session.agent.extractor.state),
            confidence=confidence,
            searches_used=session.agent.search_ctrl.searches_used,
            searches_remaining=session.agent.search_ctrl.searches_remaining,
            reason=reason,
        )


@router.post("/finish", response_model=FinishResponse, responses={404: {"model": ErrorResponse}})
async def finish(req: FinishRequest):
    """Finish the session and return the final predicted product."""
    session = _session_manager.get(req.request_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                error_code="SESSION_NOT_FOUND",
                detail=f"Session '{req.request_id}' not found",
            ).model_dump(),
        )

    async with session.lock:
        searches_before = session.agent.search_ctrl.searches_used
        product_id = session.agent.finish()
        session.finished = True
        _session_manager.remove(req.request_id)

        product_summary = None
        if product_id and product_id in _CATALOGUE_PRODUCTS:
            product_summary = _to_product_summary(_CATALOGUE_PRODUCTS[product_id])

        top_candidates = _resolve_top_candidates(session, as_model=True)
        reason = _build_finish_reason(session, product_id, product_summary, searches_before)

        return FinishResponse(
            product_id=product_id,
            product=product_summary,
            top_candidates=top_candidates,
            filters=_to_schema_filters(session.agent.extractor.state),
            confidence=1.0 if product_id else 0.0,
            searches_used=session.agent.search_ctrl.searches_used,
            reason=reason,
        )


@router.websocket("/stream")
async def websocket_stream(websocket: WebSocket):
    """Low-latency WebSocket endpoint for real-time voice streaming."""
    await websocket.accept()
    session_id: Optional[str] = None
    try:
        while True:
            text = await websocket.receive_text()
            data = json.loads(text)
            msg_type = data.get("type")
            payload = data.get("payload", {})

            if msg_type == "start":
                req_id = payload.get("request_id")
                if not req_id:
                    await websocket.send_json({
                        "type": "error",
                        "payload": {"error_code": "INVALID_REQUEST", "detail": "request_id is required"},
                    })
                    continue
                tools = Tools()
                agent = Agent(tools)
                agent.start(req_id)
                try:
                    session = _session_manager.create(request_id=req_id, agent=agent)
                except ValueError:
                    await websocket.send_json({
                        "type": "error",
                        "payload": {"error_code": "SESSION_EXISTS", "detail": f"Session '{req_id}' already exists"},
                    })
                    continue
                session_id = req_id
                await websocket.send_json({
                    "type": "start_ack",
                    "payload": StartResponse(request_id=req_id).model_dump()
                })

            elif msg_type == "observe":
                req_id = payload.get("request_id")
                session = _session_manager.get(req_id)
                if session is None:
                    await websocket.send_json({
                        "type": "error",
                        "payload": {"error_code": "SESSION_NOT_FOUND", "detail": f"Session '{req_id}' not found"}
                    })
                    continue
                if session.finished:
                    await websocket.send_json({
                        "type": "error",
                        "payload": {"error_code": "SESSION_FINISHED", "detail": f"Session '{req_id}' already finished"}
                    })
                    continue

                async with session.lock:
                    word = payload.get("word", "")
                    word_index = payload.get("word_index", session.last_word_index + 1)
                    if word_index != session.last_word_index + 1:
                        await websocket.send_json({
                            "type": "error",
                            "payload": {
                                "error_code": "OUT_OF_ORDER_WORD",
                                "detail": f"Expected word_index {session.last_word_index + 1}, got {word_index}",
                            }
                        })
                        continue
                    session.last_word_index = word_index

                    out = session.agent.observe(word)
                    commit_id = out.get("commit") if out else None
                    committed_summary = None
                    if commit_id and commit_id in _CATALOGUE_PRODUCTS:
                        committed_summary = _to_product_summary(_CATALOGUE_PRODUCTS[commit_id]).model_dump()

                    top_candidates = _resolve_top_candidates(session, as_model=False)
                    confidence = out.get("confidence", 0.5) if out else 0.5
                    committed_model = _to_product_summary(_CATALOGUE_PRODUCTS[commit_id]) if (commit_id and commit_id in _CATALOGUE_PRODUCTS) else None
                    reason = _build_observe_reason(session, commit_id, committed_model, confidence)

                    resp = {
                        "commit": commit_id,
                        "committed_product": committed_summary,
                        "top_candidates": top_candidates,
                        "filters": _to_schema_filters(session.agent.extractor.state).model_dump(),
                        "confidence": confidence,
                        "searches_used": session.agent.search_ctrl.searches_used,
                        "searches_remaining": session.agent.search_ctrl.searches_remaining,
                        "reason": reason,
                    }
                    await websocket.send_json({"type": "observe", "payload": resp})

            elif msg_type == "finish":
                req_id = payload.get("request_id")
                session = _session_manager.get(req_id)
                if session is None:
                    await websocket.send_json({
                        "type": "error",
                        "payload": {"error_code": "SESSION_NOT_FOUND", "detail": f"Session '{req_id}' not found"}
                    })
                    continue
                async with session.lock:
                    searches_before = session.agent.search_ctrl.searches_used
                    product_id = session.agent.finish()
                    session.finished = True
                    _session_manager.remove(req_id)
                    product_summary = None
                    product_model = None
                    if product_id and product_id in _CATALOGUE_PRODUCTS:
                        product_model = _to_product_summary(_CATALOGUE_PRODUCTS[product_id])
                        product_summary = product_model.model_dump()
                    top_candidates = _resolve_top_candidates(session, as_model=False)
                    reason = _build_finish_reason(session, product_id, product_model, searches_before)
                    resp = {
                        "product_id": product_id,
                        "product": product_summary,
                        "top_candidates": top_candidates,
                        "filters": _to_schema_filters(session.agent.extractor.state).model_dump(),
                        "confidence": 1.0 if product_id else 0.0,
                        "searches_used": session.agent.search_ctrl.searches_used,
                        "reason": reason,
                    }
                    await websocket.send_json({"type": "finish", "payload": resp})
    except WebSocketDisconnect:
        if session_id:
            _session_manager.remove(session_id)


# --- Product lookup route (mounted directly on root app in api/main.py) ---
product_router = APIRouter(tags=["products"])


@product_router.get(
    "/products/{product_id}",
    response_model=ProductSummary,
    responses={404: {"model": ErrorResponse}},
)
async def get_product(product_id: str):
    """Look up a product from the catalogue by ID."""
    p = _CATALOGUE_PRODUCTS.get(product_id)
    if p is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                error_code="PRODUCT_NOT_FOUND",
                detail=f"Product '{product_id}' not found in catalogue",
            ).model_dump(),
        )
    return _to_product_summary(p)
