"""FastAPI application serving the ArchMind AI requirements intake chat endpoints."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from pathlib import Path

from archmind.api.cycles_routes import create_cycles_router
from archmind.api.pipeline_routes import create_pipeline_router
from archmind.api.platform_routes import DEFAULT_DB_PATH, create_platform_router
from archmind.api.site_routes import create_site_router
from archmind.api.studio_routes import create_studio_router
from archmind.platform import PlatformDB
from archmind.api.store import InMemorySessionStore, SessionStore
from archmind.intake.engine import ConversationEngine
from archmind.intake.extractor import IntakeExtractor
from archmind.intake.schemas import (
    ChatRequest,
    ChatResponse,
    ChatSessionState,
    IntakeDraft,
    SummaryUpdateRequest,
)
from archmind.models.building import Requirements


def create_app(
    extractor: IntakeExtractor | None = None,
    store: SessionStore | None = None,
) -> FastAPI:
    """Create configured FastAPI instance with intake chat endpoints."""
    app = FastAPI(
        title="ArchMind AI API",
        version="0.1.0",
        description="Structured requirements intake chat (never generates geometry).",
    )

    allowed_origins_env = os.environ.get(
        "ARCHMIND_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    )
    origins = [origin.strip() for origin in allowed_origins_env.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    engine = ConversationEngine(extractor=extractor)
    session_store: SessionStore = store or InMemorySessionStore()

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "extractor_mode": getattr(engine.extractor, "mode", "rule_based"),
        }

    @app.get("/api/chat/schema")
    def intake_schema() -> dict[str, object]:
        return {
            "intake_draft": IntakeDraft.model_json_schema(),
            "requirements": Requirements.model_json_schema(),
        }

    @app.post("/api/chat/sessions", response_model=ChatResponse)
    def create_session() -> ChatResponse:
        state = engine.create_session()
        session_store.save(state)
        return ChatResponse(
            session_id=state.session_id,
            assistant_message=state.messages[-1].content,
            state=state,
        )

    @app.get("/api/chat/sessions/{session_id}", response_model=ChatSessionState)
    def get_session(session_id: str) -> ChatSessionState:
        state = session_store.get(session_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        return state

    @app.post("/api/chat", response_model=ChatResponse)
    def post_chat_message(request: ChatRequest) -> ChatResponse:
        if request.session_id:
            state = session_store.get(request.session_id)
            if state is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Session '{request.session_id}' not found.",
                )
        else:
            state = engine.create_session()

        response = engine.handle_message(state, request.message)
        session_store.save(response.state)
        return response

    @app.patch("/api/chat/sessions/{session_id}/summary", response_model=ChatResponse)
    def update_summary(session_id: str, edit: SummaryUpdateRequest) -> ChatResponse:
        state = session_store.get(session_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        response = engine.apply_summary_edit(state, edit)
        session_store.save(response.state)
        return response

    @app.get("/api/chat/sessions/{session_id}/requirements", response_model=Requirements)
    def get_canonical_requirements(session_id: str) -> Requirements:
        state = session_store.get(session_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        unresolved = [c for c in state.conflicts if not c.resolved]
        if unresolved:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Unresolved conflicts remain.",
                    "conflicts": [c.model_dump(mode="json") for c in unresolved],
                },
            )
        reqs = state.canonical_requirements
        if reqs is None:
            missing = [f.value for f, st in state.field_status.items() if st.value != "confirmed"]
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Core requirements are incomplete.",
                    "incomplete_fields": missing,
                },
            )
        return reqs

    @app.middleware("http")
    async def add_security_headers(request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp

    db_path = Path(os.environ.get("ARCHMIND_DB_PATH", str(DEFAULT_DB_PATH)))
    shared_db = PlatformDB(db_path)
    app.include_router(create_site_router(db=shared_db))
    app.include_router(create_platform_router(db=shared_db))
    app.include_router(create_studio_router())
    app.include_router(create_pipeline_router())
    app.include_router(create_cycles_router())
    return app


app = create_app()
