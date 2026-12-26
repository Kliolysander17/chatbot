"""Web server: JSON API plus the files in frontend/."""

import json
import logging
import sqlite3
from collections.abc import Iterator
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import auth
from backend.config import ROOT_DIR, Config, ConfigError, load_config
from backend.database import Database
from backend.gemini_client import MAX_TITLE_LENGTH, ChatError, make_title, stream_reply

logger = logging.getLogger(__name__)

COOKIE_NAME = "session"
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; "
        "style-src 'self' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class Credentials(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


class NewTitle(BaseModel):
    title: str = Field(max_length=200)


class ChatMessage(BaseModel):
    message: str = Field(max_length=20000)
    conversation_id: int | None = None


def create_app(db: Database | None = None) -> FastAPI:
    """Build the app. Tests pass their own temporary database."""
    db = db or Database(ROOT_DIR / "data" / "chatbot.db")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Reject changes requested by other websites (CSRF).
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin:
            if urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Request blocked."}, status_code=403)
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    # Only answer to local addresses. Add your domain here before deploying.
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        return JSONResponse({"detail": "That input is invalid or too long."}, status_code=422)

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, error: sqlite3.Error):
        logger.error("Database error", exc_info=error)
        return JSONResponse({"detail": "The database is unavailable."}, status_code=500)

    def current_user(request: Request) -> dict:
        token = request.cookies.get(COOKIE_NAME)
        user = auth.session_user(db, token) if token else None
        if user is None:
            raise HTTPException(401, "Please log in.")
        return user

    def sign_in(response: Response, user: dict) -> dict:
        response.set_cookie(
            COOKIE_NAME,
            auth.start_session(db, user["id"]),
            max_age=auth.SESSION_SECONDS,
            httponly=True,  # JavaScript cannot read it
            samesite="strict",
        )
        return user

    @app.post("/api/register")
    def register(body: Credentials, response: Response):
        try:
            user = auth.register(db, body.username, body.password)
        except auth.AuthError as error:
            raise HTTPException(400, str(error)) from error
        return sign_in(response, user)

    @app.post("/api/login")
    def log_in(body: Credentials, response: Response):
        try:
            user = auth.log_in(db, body.username, body.password)
        except auth.AuthError as error:
            raise HTTPException(400, str(error)) from error
        return sign_in(response, user)

    @app.post("/api/logout")
    def log_out(request: Request, response: Response):
        token = request.cookies.get(COOKIE_NAME)
        if token:
            auth.end_session(db, token)
        response.delete_cookie(COOKIE_NAME)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: dict = Depends(current_user)):
        return user

    @app.get("/api/conversations")
    def conversations(user: dict = Depends(current_user)):
        return db.list_conversations(user["id"])

    @app.get("/api/conversations/{conversation_id}/messages")
    def messages(conversation_id: int, user: dict = Depends(current_user)):
        if not db.owns_conversation(user["id"], conversation_id):
            raise HTTPException(404, "Chat not found.")
        return db.get_messages(user["id"], conversation_id)

    @app.patch("/api/conversations/{conversation_id}")
    def rename(conversation_id: int, body: NewTitle, user: dict = Depends(current_user)):
        title = " ".join(body.title.split())[:MAX_TITLE_LENGTH]
        if not title:
            raise HTTPException(400, "The name is empty. Type a name first.")
        if not db.rename_conversation(user["id"], conversation_id, title):
            raise HTTPException(404, "Chat not found.")
        return {"id": conversation_id, "title": title}

    @app.delete("/api/conversations/{conversation_id}")
    def delete(conversation_id: int, user: dict = Depends(current_user)):
        if not db.delete_conversation(user["id"], conversation_id):
            raise HTTPException(404, "Chat not found.")
        return {"ok": True}

    @app.post("/api/chat")
    def chat(body: ChatMessage, user: dict = Depends(current_user)):
        question = body.message.strip()
        if not question:
            raise HTTPException(400, "Your question is empty. Type something first.")
        history = []
        if body.conversation_id is not None:
            if not db.owns_conversation(user["id"], body.conversation_id):
                raise HTTPException(404, "Chat not found.")
            history = db.get_messages(user["id"], body.conversation_id)
        try:
            config = load_config()
        except ConfigError as error:
            raise HTTPException(500, str(error)) from error

        history.append({"role": "user", "content": question})
        events = _reply_events(db, config, user["id"], body.conversation_id, history)
        return StreamingResponse(events, media_type="application/x-ndjson")

    app.mount("/", StaticFiles(directory=ROOT_DIR / "frontend", html=True), name="frontend")
    return app


def _reply_events(
    db: Database, config: Config, user_id: int, conversation_id: int | None, history: list[dict]
) -> Iterator[str]:
    """Yield one JSON object per line: chunk, then done or error."""

    def line(**event) -> str:
        return json.dumps(event) + "\n"

    question = history[-1]["content"]
    chunks = []
    try:
        for chunk in stream_reply(config, history):
            chunks.append(chunk)
            yield line(type="chunk", text=chunk)
    except ChatError as error:
        yield line(type="error", message=str(error))
        return

    # Saved only after a successful reply, so failed requests leave no empty chats.
    answer = "".join(chunks)
    try:
        if conversation_id is None:
            title = make_title(config, question, answer)
            conversation_id = db.create_conversation(user_id, title)
        saved = db.add_exchange(user_id, conversation_id, question, answer)
    except sqlite3.Error:
        logger.exception("Could not save the reply")
        saved = False
    if saved:
        yield line(type="done", conversation_id=conversation_id)
    else:
        yield line(type="error", message="The reply could not be saved.")


app = create_app()
