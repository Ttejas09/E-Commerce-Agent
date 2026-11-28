"""FastAPI application entrypoint mounting REST/WebSocket agent routes and root product lookup."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api.routes import agent as agent_routes, health
from api.schemas import ErrorResponse


@asynccontextmanager
async def _lifespan(app: FastAPI):
    stop_event = asyncio.Event()

    async def _periodic_cleanup():
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=60.0)
            except asyncio.TimeoutError:
                agent_routes.cleanup_expired_sessions()

    task = asyncio.create_task(_periodic_cleanup())
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Anticipatory Commerce Agent", lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def _http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """Flatten structured ErrorResponse dicts to top-level JSON matching api_contract.json."""
    if isinstance(exc.detail, dict) and "error_code" in exc.detail and "detail" in exc.detail:
        payload = ErrorResponse(**exc.detail).model_dump()
    else:
        payload = ErrorResponse(
            error_code=f"HTTP_{exc.status_code}",
            detail=str(exc.detail),
        ).model_dump()
    return JSONResponse(status_code=exc.status_code, content=payload)


# API routers must be mounted before StaticFiles SPA fallback
app.include_router(health.router)
app.include_router(agent_routes.router)
app.include_router(agent_routes.product_router)

_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
