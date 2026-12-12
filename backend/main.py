"""FastAPI application entrypoint for SATY Personal AI Desktop Assistant."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api.routes import build_api_router
from backend.api.websocket import register_ws_routes
from backend.config import get_settings
from backend.core.assistant import SatyAssistant


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_directories()
    assistant = SatyAssistant()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        # Always release webcam hardware cleanly on shutdown
        assistant.webcam.deactivate()

    app = FastAPI(
        title="SATY — Personal AI Desktop Assistant",
        version="1.0.0",
        lifespan=lifespan,
    )

    allowed_origins = [
        settings.saty_frontend_origin,
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(build_api_router(assistant))
    app.include_router(register_ws_routes(assistant))

    dist_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend")

    app.state.assistant = assistant
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("backend.main:app", host=cfg.saty_host, port=cfg.saty_port, reload=False)
