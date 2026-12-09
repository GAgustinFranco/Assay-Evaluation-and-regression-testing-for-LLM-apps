"""Paused agent sessions shared across HTTP requests.

LangGraph's `InMemorySaver` keeps each thread's checkpoints in this process, so a session can
pause at an approval in one request and resume in the next. Limitation (documented): sessions
are lost on restart and not shared between API workers; a Postgres checkpointer would fix both.
"""

import uuid
from collections import OrderedDict
from dataclasses import dataclass
from functools import cache

from langgraph.checkpoint.memory import InMemorySaver

from app.core.config import ProviderName

MAX_SESSIONS = 500


@dataclass(frozen=True, slots=True)
class AgentSession:
    project_id: uuid.UUID
    provider: ProviderName
    model: str


class AgentSessions:
    def __init__(self, max_sessions: int = MAX_SESSIONS) -> None:
        self.checkpointer = InMemorySaver()
        self.max_sessions = max_sessions
        # OrderedDict remembers insertion order: the first key is the oldest session.
        self._sessions: OrderedDict[str, AgentSession] = OrderedDict()

    def add(self, thread_id: str, session: AgentSession) -> None:
        self._sessions[thread_id] = session
        while len(self._sessions) > self.max_sessions:
            oldest, _ = self._sessions.popitem(last=False)
            self.checkpointer.delete_thread(oldest)

    def get(self, thread_id: str, project_id: uuid.UUID) -> AgentSession | None:
        """The session, only if it belongs to `project_id` (tenancy)."""
        session = self._sessions.get(thread_id)
        return session if session is not None and session.project_id == project_id else None


@cache  # one registry per process (a FastAPI dependency; tests override it)
def get_agent_sessions() -> AgentSessions:
    return AgentSessions()
