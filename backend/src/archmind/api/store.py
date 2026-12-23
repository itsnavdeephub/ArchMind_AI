"""Session store abstraction for intake chat sessions (swappable for PostgreSQL later)."""

from __future__ import annotations

from threading import Lock
from typing import Protocol

from archmind.intake.schemas import ChatSessionState


class SessionStore(Protocol):
    """Storage interface for ChatSessionState objects."""

    def get(self, session_id: str) -> ChatSessionState | None:
        ...

    def save(self, state: ChatSessionState) -> None:
        ...


class InMemorySessionStore:
    """Thread-safe in-memory session store storing deep copies of session state."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._sessions: dict[str, ChatSessionState] = {}

    def get(self, session_id: str) -> ChatSessionState | None:
        with self._lock:
            state = self._sessions.get(session_id)
            return state.model_copy(deep=True) if state is not None else None

    def save(self, state: ChatSessionState) -> None:
        with self._lock:
            self._sessions[state.session_id] = state.model_copy(deep=True)
