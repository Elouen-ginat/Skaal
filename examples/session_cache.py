"""Session cache example demonstrating the `Store[T, Redis]` type-pin and TTLs.

`Sessions` and `Tokens` pin the second generic parameter to ``Redis``, which
flows through the inference layer as ``ResourceOverrides.backend == "redis"``
and tells the binder to use Redis regardless of environment defaults. TTL
behaviour is wired in two places: a class-level default via
``default_ttl`` and per-call overrides on the
``set`` / ``add`` calls.

Run locally:

    docker run --rm -p 6379:6379 redis:7-alpine            # one terminal
    skaal run examples.session_cache:app                   # another terminal

Try it:

    curl -s localhost:8000/sessions/demo -X POST | jq
    curl -s localhost:8000/sessions/demo | jq
    curl -s localhost:8000/sessions/demo/touch -X POST | jq
    curl -s localhost:8000/tokens/demo -X POST | jq
    curl -s localhost:8000/sessions | jq
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, ClassVar

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from skaal import App, Store
from skaal.backends.tokens import Redis

app = App("session-cache")
api = FastAPI(title="Skaal Session Cache Example")


class SessionRecord(BaseModel):
    id: str
    user_id: str
    issued_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_seen_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TokenRecord(BaseModel):
    id: str
    scope: str
    issued_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@app.storage
class Sessions(Store[SessionRecord, Redis]):
    """Session rows expire after 30 minutes unless a write overrides the TTL."""

    default_ttl: ClassVar[str] = "30m"


@app.storage
class Tokens(Store[TokenRecord, Redis]):
    """Short-lived token cache with per-call TTL overrides."""

    default_ttl: ClassVar[str] = "15m"


@app.expose()
async def create_session(session_id: str, user_id: str) -> dict[str, Any]:
    record = SessionRecord(id=session_id, user_id=user_id)
    await Sessions.set(session_id, record)
    return record.model_dump()


@app.expose()
async def touch_session(session_id: str, extend_for: str = "45m") -> dict[str, Any]:
    session = await Sessions.get(session_id)
    if session is None:
        return {"error": f"Session {session_id!r} not found"}
    session.last_seen_at = datetime.now(timezone.utc).isoformat()
    await Sessions.set(session_id, session, ttl=extend_for)
    return {"session": session.model_dump(), "ttl": extend_for}


@app.expose()
async def issue_token(token_id: str, scope: str = "api") -> dict[str, Any]:
    token = TokenRecord(id=token_id, scope=scope)
    await Tokens.add(token, ttl="5m")
    return {"token": token.model_dump(), "ttl": "5m"}


@app.expose()
async def get_session(session_id: str) -> dict[str, Any]:
    session = await Sessions.get(session_id)
    if session is None:
        return {"error": f"Session {session_id!r} not found or expired"}
    return session.model_dump()


@app.expose()
async def list_sessions() -> dict[str, Any]:
    return {"sessions": [session.model_dump() for _, session in await Sessions.list()]}


@api.post("/sessions/{session_id}")
async def create_session_route(session_id: str, user_id: str = "demo-user") -> dict[str, Any]:
    return await create_session(session_id=session_id, user_id=user_id)


@api.get("/sessions/{session_id}")
async def get_session_route(session_id: str) -> dict[str, Any]:
    result = await get_session(session_id=session_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@api.post("/sessions/{session_id}/touch")
async def touch_session_route(session_id: str, extend_for: str = "45m") -> dict[str, Any]:
    result = await touch_session(session_id=session_id, extend_for=extend_for)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@api.post("/tokens/{token_id}")
async def issue_token_route(token_id: str, scope: str = "api") -> dict[str, Any]:
    return await issue_token(token_id=token_id, scope=scope)


@api.get("/sessions")
async def list_sessions_route() -> dict[str, Any]:
    return await list_sessions()


app.mount("/", api)


app.env("local", target="local")
app.env("prod", target="aws", project="session-cache", region="us-east-1")

__all__ = ["api", "app"]
