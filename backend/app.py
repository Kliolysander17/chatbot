"""Web server: JSON API plus the files in frontend/."""

import json
import logging
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from typing import Literal
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import auth
from backend.config import ROOT_DIR, Config, ConfigError, load_config
from backend.database import Database
from backend.files import FileError, read_files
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


class ConversationChange(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    project_id: int | None = None  # sending null removes the chat from its project


class Project(BaseModel):
    name: str = Field(max_length=200)
    instructions: str = Field(default="", max_length=4000)


class Feedback(BaseModel):
    value: Literal[1, -1] | None


class Upload(BaseModel):
    name: str = Field(max_length=255)
    data: str = Field(max_length=7_000_000)  # base64 of at most 5 MB


class ChatMessage(BaseModel):
    message: str = Field(max_length=20000)
    conversation_id: int | None = None
    project_id: int | None = None  # only used when starting a new chat
    files: list[Upload] = Field(default=[], max_length=3)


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
    def change(conversation_id: int, body: ConversationChange, user: dict = Depends(current_user)):
        if body.title is not None:
            title = " ".join(body.title.split())[:MAX_TITLE_LENGTH]
            if not title:
                raise HTTPException(400, "The name is empty. Type a name first.")
            if not db.rename_conversation(user["id"], conversation_id, title):
                raise HTTPException(404, "Chat not found.")
        if "project_id" in body.model_fields_set:
            if not db.move_conversation(user["id"], conversation_id, body.project_id):
                raise HTTPException(404, "Chat or project not found.")
        conversation = db.get_conversation(user["id"], conversation_id)
        if conversation is None:
            raise HTTPException(404, "Chat not found.")
        return conversation

    @app.delete("/api/conversations/{conversation_id}")
    def delete(conversation_id: int, user: dict = Depends(current_user)):
        if not db.delete_conversation(user["id"], conversation_id):
            raise HTTPException(404, "Chat not found.")
        return {"ok": True}

    @app.get("/api/attachments/{attachment_id}")
    def attachment(attachment_id: int, user: dict = Depends(current_user)):
        file = db.get_attachment(user["id"], attachment_id)
        if file is None:
            raise HTTPException(404, "File not found.")
        # Only images are shown in the browser. Everything else is downloaded.
        how = "inline" if file["mime_type"].startswith("image/") else "attachment"
        headers = {"Content-Disposition": f"{how}; filename*=UTF-8''{quote(file['name'])}"}
        return Response(file["data"], media_type=file["mime_type"], headers=headers)

    @app.put("/api/messages/{message_id}/feedback")
    def feedback(message_id: int, body: Feedback, user: dict = Depends(current_user)):
        if not db.set_feedback(user["id"], message_id, body.value):
            raise HTTPException(404, "Message not found.")
        return {"ok": True}

    def project_name(body: Project) -> str:
        name = " ".join(body.name.split())[:MAX_TITLE_LENGTH]
        if not name:
            raise HTTPException(400, "The project needs a name.")
        return name

    @app.get("/api/projects")
    def projects(user: dict = Depends(current_user)):
        return db.list_projects(user["id"])

    @app.post("/api/projects")
    def create_project(body: Project, user: dict = Depends(current_user)):
        project_id = db.create_project(user["id"], project_name(body), body.instructions.strip())
        return db.get_project(user["id"], project_id)

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: int, body: Project, user: dict = Depends(current_user)):
        name, instructions = project_name(body), body.instructions.strip()
        if not db.update_project(user["id"], project_id, name, instructions):
            raise HTTPException(404, "Project not found.")
        return db.get_project(user["id"], project_id)

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: int, user: dict = Depends(current_user)):
        if not db.delete_project(user["id"], project_id):
            raise HTTPException(404, "Project not found.")
        return {"ok": True}

    @app.post("/api/chat")
    def chat(body: ChatMessage, user: dict = Depends(current_user)):
        try:
            files = read_files([(upload.name, upload.data) for upload in body.files])
        except FileError as error:
            raise HTTPException(400, str(error)) from error
        question = body.message.strip()
        if not question and files:
            question = "Please look at the attached file."
        if not question:
            raise HTTPException(400, "Your question is empty. Type something first.")
        history = []
        project_id = body.project_id
        if body.conversation_id is not None:
            conversation = db.get_conversation(user["id"], body.conversation_id)
            if conversation is None:
                raise HTTPException(404, "Chat not found.")
            project_id = conversation["project_id"]
            history = db.get_messages(user["id"], body.conversation_id, with_data=True)
        project = None
        if project_id is not None:
            project = db.get_project(user["id"], project_id)
            if project is None:
                raise HTTPException(404, "Project not found.")
        try:
            config = load_config()
        except ConfigError as error:
            raise HTTPException(500, str(error)) from error
        if project and project["instructions"]:
            prompt = f"{config.system_prompt}\n\nProject instructions:\n{project['instructions']}"
            config = replace(config, system_prompt=prompt)

        history.append({"role": "user", "content": question, "files": files})
        events = _reply_events(db, config, user["id"], body.conversation_id, project_id, history)
        return StreamingResponse(events, media_type="application/x-ndjson")

    app.mount("/", StaticFiles(directory=ROOT_DIR / "frontend", html=True), name="frontend")
    return app


def _reply_events(
    db: Database,
    config: Config,
    user_id: int,
    conversation_id: int | None,
    project_id: int | None,
    history: list[dict],
) -> Iterator[str]:
    """Yield one JSON object per line: chunk, then done or error."""

    def line(**event) -> str:
        return json.dumps(event) + "\n"

    question, files = history[-1]["content"], history[-1]["files"]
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
    message_id = None
    try:
        if conversation_id is None:
            title = make_title(config, question, answer)
            conversation_id = db.create_conversation(user_id, title, project_id)
        message_id = db.add_exchange(user_id, conversation_id, question, answer, files)
    except sqlite3.Error:
        logger.exception("Could not save the reply")
    if message_id:
        saved = db.get_messages(user_id, conversation_id)[-2]["files"]
        yield line(
            type="done", conversation_id=conversation_id, message_id=message_id, files=saved
        )
    else:
        yield line(type="error", message="The reply could not be saved.")


app = create_app()
