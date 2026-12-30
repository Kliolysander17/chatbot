"""Web server: JSON API plus the files in frontend/."""

import json
import logging
import os
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Literal
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import auth, google_auth
from backend.account import account_routes, load_settings, second_step_ok
from backend.config import ROOT_DIR, Config, ConfigError, load_config, load_google_keys, web_search_enabled
from backend.database import Database
from backend.files import (
    MAX_PROJECT_BYTES,
    MAX_PROJECT_FILES,
    FileError,
    read_files,
)
from backend.gemini_client import MAX_TITLE_LENGTH, ChatError, make_title, stream_reply
from backend.preferences import feedback_guidance, personal_guidance
from backend.ratelimit import Attempts

logger = logging.getLogger(__name__)

COOKIE_NAME = "session"
STATE_COOKIE = "google_state"
SECOND_STEP_COOKIE = "google_step"
VERSION = "1.0.0"
STATE_SECONDS = 600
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
    username: str = Field(max_length=254)  # an email is also accepted when logging in
    password: str = Field(max_length=200)
    email: str = Field(default="", max_length=254)
    code: str = Field(default="", max_length=40)  # two-step verification


class ChatIds(BaseModel):
    ids: list[int] = Field(max_length=1000)


class ConversationChange(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    project_id: int | None = None  # sending null removes the chat from its project


class Project(BaseModel):
    name: str = Field(max_length=200)
    instructions: str = Field(default="", max_length=4000)


class Feedback(BaseModel):
    value: Literal[1, -1] | None
    note: str = Field(default="", max_length=300)


class Upload(BaseModel):
    name: str = Field(max_length=255)
    data: str = Field(max_length=7_000_000)  # base64 of at most 5 MB


class ChatMessage(BaseModel):
    message: str = Field(max_length=20000)
    conversation_id: int | None = None
    project_id: int | None = None  # only used when starting a new chat
    files: list[Upload] = Field(default=[], max_length=3)
    web_search: bool = False
    replace_from: int | None = None  # id of the question being edited or regenerated
    request_id: str = Field(default="", max_length=64)  # used by the Stop button


class SecondStep(BaseModel):
    code: str = Field(max_length=40)


class Stop(BaseModel):
    request_id: str = Field(min_length=1, max_length=64)


def allowed_hosts() -> list[str]:
    """Local addresses, plus the domain of the host (Render sets its own)."""
    extra = f'{os.getenv("ALLOWED_HOSTS", "")},{os.getenv("RENDER_EXTERNAL_HOSTNAME", "")}'
    local = ["localhost", "127.0.0.1", "testserver"]
    return local + [host.strip() for host in extra.split(",") if host.strip()]


def is_https(request: Request) -> bool:
    return request.url.scheme == "https"


def create_app(db: Database | None = None) -> FastAPI:
    """Build the app. Tests pass their own temporary database."""
    db = db or Database(ROOT_DIR / "data" / "chatbot.db")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    google_logins: dict[str, dict] = {}  # Google logins in progress, by state
    attempts = Attempts()
    google_steps: dict[str, dict] = {}  # Google logins waiting for a code
    stopped: set[tuple[int, str]] = set()  # replies the user asked to stop
    too_many = "Too many failed attempts. Try again in 15 minutes."

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Reject changes requested by other websites (CSRF).
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin:
            if urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Request blocked."}, status_code=403)
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts())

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

    def sign_in(request: Request, response: Response, user: dict) -> dict:
        response.set_cookie(
            COOKIE_NAME,
            auth.start_session(db, user["id"], request.headers.get("user-agent", "")),
            max_age=auth.SESSION_SECONDS,
            httponly=True,  # JavaScript cannot read it
            secure=is_https(request),
            samesite="strict",
        )
        return user

    @app.post("/api/register")
    def register(body: Credentials, request: Request, response: Response):
        if not body.email.strip():
            raise HTTPException(400, "Enter your email address.")
        try:
            user = auth.register(db, body.username, body.password, body.email)
        except auth.AuthError as error:
            raise HTTPException(400, str(error)) from error
        return sign_in(request, response, user)

    @app.post("/api/login")
    def log_in(body: Credentials, request: Request, response: Response):
        address = request.client.host if request.client else "unknown"
        account = f"login:{address}:{body.username.strip().lower()}"
        # Behind a proxy the address can be faked, so also limit each username.
        name = f"name:{body.username.strip().lower()}"
        if (attempts.blocked(account, 5) or attempts.blocked(f"ip:{address}", 20)
                or attempts.blocked(name, 30)):
            raise HTTPException(429, too_many)
        try:
            user = auth.log_in(db, body.username, body.password)
        except auth.AuthError as error:
            attempts.fail(account)
            attempts.fail(f"ip:{address}")
            attempts.fail(name)
            raise HTTPException(400, str(error)) from error
        if db.get_two_factor(user["id"])["enabled"]:
            if not body.code.strip():
                return {"need_code": True}
            check_code(user["id"], body.code)
        attempts.clear(account)
        return sign_in(request, response, user)

    def check_code(user_id: int, code: str) -> None:
        key = f"2fa:{user_id}"
        if attempts.blocked(key, 5):
            raise HTTPException(429, too_many)
        if not second_step_ok(db, user_id, code):
            attempts.fail(key)
            raise HTTPException(400, "That code is not right.")
        attempts.clear(key)

    @app.post("/api/auth/google/code")
    def google_second_step(body: SecondStep, request: Request, response: Response):
        ticket = request.cookies.get(SECOND_STEP_COOKIE, "")
        waiting = google_steps.get(ticket)
        if waiting is None or waiting["expires"] < time.time():
            raise HTTPException(400, "That took too long. Click Continue with Google again.")
        check_code(waiting["user"]["id"], body.code)
        google_steps.pop(ticket, None)
        response.delete_cookie(SECOND_STEP_COOKIE)
        return sign_in(request, response, waiting["user"])

    @app.get("/api/about")
    def about():
        url = os.getenv("GITHUB_URL", "").strip().rstrip("/")
        return {
            "version": VERSION,
            "github": url if url.startswith("https://") else "",
            "web_search": web_search_enabled(),
        }

    @app.get("/api/auth/google/start")
    def google_start(request: Request):
        keys = load_google_keys()
        if keys is None:
            return RedirectResponse("/?google=unset", status_code=303)
        now = time.time()
        for old in [s for s, login in google_logins.items() if login["expires"] < now]:
            google_logins.pop(old, None)
        token = request.cookies.get(COOKIE_NAME)
        user = auth.session_user(db, token) if token else None
        state = secrets.token_urlsafe(32)
        login = {
            "nonce": secrets.token_urlsafe(32),
            "verifier": secrets.token_urlsafe(64),
            "link_to": user["id"] if user else None,
            "expires": now + STATE_SECONDS,
        }
        google_logins[state] = login
        redirect_uri = str(request.url_for("google_callback"))
        url = google_auth.authorization_url(
            keys[0], redirect_uri, state, login["nonce"], login["verifier"]
        )
        response = RedirectResponse(url, status_code=303)
        # Lax, so the browser still sends it when Google redirects back here.
        response.set_cookie(
            STATE_COOKIE, state, max_age=STATE_SECONDS, httponly=True, samesite="lax",
            secure=is_https(request),
        )
        return response

    @app.get("/api/auth/google/callback")
    def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
        def back(problem: str = ""):
            response = RedirectResponse(f"/?google={problem}" if problem else "/", status_code=303)
            response.delete_cookie(STATE_COOKIE)
            return response

        keys = load_google_keys()
        # The state must match the cookie of the browser that started the login.
        if keys is None or not state or state != request.cookies.get(STATE_COOKIE):
            return back("failed")
        login = google_logins.pop(state, None)
        if login is None or login["expires"] < time.time():
            return back("failed")
        if error or not code:
            return back("cancelled")
        try:
            identity = google_auth.fetch_identity(
                *keys, str(request.url_for("google_callback")),
                code, login["verifier"], login["nonce"],
            )
            user = auth.google_log_in(db, identity["sub"], identity["email"], login["link_to"])
        except google_auth.GoogleError as problem:
            logger.warning("Google login failed: %s", problem)
            return back("failed")
        except auth.AuthError as problem:
            return back(str(problem))
        if login["link_to"] is None and db.get_two_factor(user["id"])["enabled"]:
            ticket = secrets.token_urlsafe(32)
            google_steps[ticket] = {"user": user, "expires": time.time() + STATE_SECONDS}
            response = back("code")
            response.set_cookie(
                SECOND_STEP_COOKIE, ticket, max_age=STATE_SECONDS, httponly=True,
                samesite="strict", secure=is_https(request),
            )
            return response
        response = back()
        sign_in(request, response, user)
        return response

    @app.post("/api/logout")
    def log_out(request: Request, response: Response):
        token = request.cookies.get(COOKIE_NAME)
        if token:
            auth.end_session(db, token)
        response.delete_cookie(COOKIE_NAME)
        return {"ok": True}

    @app.post("/api/conversations/delete")
    def delete_many(body: ChatIds, user: dict = Depends(current_user)):
        return {"deleted": db.delete_conversations(user["id"], body.ids)}

    @app.get("/api/conversations")
    def conversations(user: dict = Depends(current_user)):
        days = load_settings(db, user["id"]).delete_after_days
        if days:
            db.delete_older_than(user["id"], int(time.time()) - days * 86400)
        return db.list_conversations(user["id"])

    @app.get("/api/search")
    def search(q: str = Query(max_length=100), user: dict = Depends(current_user)):
        return db.search_conversations(user["id"], q.strip())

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

    @app.get("/api/messages/{message_id}/suggestions")
    def suggestions(message_id: int, user: dict = Depends(current_user)):
        html = db.get_suggestions(user["id"], message_id)
        if not html:
            raise HTTPException(404, "Not found.")
        # Google's snippet needs inline styles. It is framed in a sandbox with no scripts.
        policy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        return Response(
            '<base target="_blank">' + html,
            media_type="text/html",
            headers={"Content-Security-Policy": policy + "frame-ancestors 'self'"},
        )

    @app.put("/api/messages/{message_id}/feedback")
    def feedback(message_id: int, body: Feedback, user: dict = Depends(current_user)):
        if not db.set_feedback(user["id"], message_id, body.value, body.note.strip()):
            raise HTTPException(404, "Message not found.")
        return {"ok": True}

    def project_name(body: Project) -> str:
        name = " ".join(body.name.split())[:MAX_TITLE_LENGTH]
        if not name:
            raise HTTPException(400, "The project needs a name.")
        return name

    def file_names(user_id: int, project_id: int) -> list[dict]:
        files = db.get_project_files(user_id, project_id)
        return [{"id": file["id"], "name": file["name"]} for file in files]

    @app.get("/api/projects")
    def projects(user: dict = Depends(current_user)):
        return [
            project | {"files": file_names(user["id"], project["id"])}
            for project in db.list_projects(user["id"])
        ]

    @app.post("/api/projects/{project_id}/files")
    def add_project_file(project_id: int, body: Upload, user: dict = Depends(current_user)):
        if db.get_project(user["id"], project_id) is None:
            raise HTTPException(404, "Project not found.")
        try:
            file = read_files([(body.name, body.data)])[0]
        except FileError as error:
            raise HTTPException(400, str(error)) from error
        existing = db.get_project_files(user["id"], project_id)
        if len(existing) >= MAX_PROJECT_FILES:
            raise HTTPException(400, f"A project can hold {MAX_PROJECT_FILES} files.")
        if sum(len(item["data"]) for item in existing) + len(file["data"]) > MAX_PROJECT_BYTES:
            raise HTTPException(400, "Project files can total at most 10 MB.")
        db.add_project_file(user["id"], project_id, file)
        return file_names(user["id"], project_id)

    @app.delete("/api/projects/{project_id}/files/{file_id}")
    def delete_project_file(project_id: int, file_id: int, user: dict = Depends(current_user)):
        if not db.delete_project_file(user["id"], project_id, file_id):
            raise HTTPException(404, "File not found.")
        return {"ok": True}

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

    @app.post("/api/chat/stop")
    def stop_reply(body: Stop, user: dict = Depends(current_user)):
        if len(stopped) > 1000:  # ids of replies that had already finished
            stopped.clear()
        stopped.add((user["id"], body.request_id))
        return {"ok": True}

    @app.post("/api/chat")
    def chat(body: ChatMessage, user: dict = Depends(current_user)):
        try:
            files = read_files([(upload.name, upload.data) for upload in body.files])
        except FileError as error:
            raise HTTPException(400, str(error)) from error
        question = body.message.strip()
        if not question and files and body.replace_from is None:
            question = "Please look at the attached file."
        history = []
        project_id = body.project_id
        if body.conversation_id is not None:
            conversation = db.get_conversation(user["id"], body.conversation_id)
            if conversation is None:
                raise HTTPException(404, "Chat not found.")
            project_id = conversation["project_id"]
            history = db.get_messages(user["id"], body.conversation_id, with_data=True)
        if body.replace_from is not None:
            index = next((
                i for i, message in enumerate(history)
                if message["id"] == body.replace_from and message["role"] == "user"
            ), None)
            if index is None:
                raise HTTPException(404, "Message not found.")
            files = files or history[index]["files"]  # keep the original attachments
            history = history[:index]
        if not question:
            raise HTTPException(400, "Your question is empty. Type something first.")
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
        if project:
            shared = db.get_project_files(user["id"], project_id)
            config = replace(config, project_files=tuple(shared))

        settings = load_settings(db, user["id"])
        personal = personal_guidance(settings)
        if personal:
            config = replace(config, system_prompt=f"{config.system_prompt}\n\n{personal}")
        guidance = feedback_guidance(db, user["id"])
        if guidance:
            config = replace(config, system_prompt=f"{config.system_prompt}\n\n{guidance}")
        config = replace(config, web_search=body.web_search and web_search_enabled())
        history.append({"role": "user", "content": question, "files": files})
        key = (user["id"], body.request_id)

        def should_stop() -> bool:
            if key not in stopped:
                return False
            stopped.discard(key)
            return True

        events = _reply_events(
            db, config, user["id"], body.conversation_id, project_id, history,
            body.replace_from, should_stop, settings.auto_title,
        )
        return StreamingResponse(events, media_type="application/x-ndjson")

    app.include_router(account_routes(db, attempts, current_user, sign_in, COOKIE_NAME))
    app.mount("/", StaticFiles(directory=ROOT_DIR / "frontend", html=True), name="frontend")
    return app


def _unique_title(title: str, existing: list[str]) -> str:
    """Add a number when the user already has a chat with this title."""
    used = {item.casefold() for item in existing}
    candidate, number = title, 1
    while candidate.casefold() in used:
        number += 1
        suffix = f" ({number})"
        candidate = title[: MAX_TITLE_LENGTH - len(suffix)] + suffix
    return candidate


def _reply_events(
    db: Database,
    config: Config,
    user_id: int,
    conversation_id: int | None,
    project_id: int | None,
    history: list[dict],
    replace_from: int | None,
    should_stop: Callable[[], bool],
    auto_title: bool,
) -> Iterator[str]:
    """Yield one JSON object per line: chunk, then done or error."""

    def line(**event) -> str:
        return json.dumps(event) + "\n"

    question, files = history[-1]["content"], history[-1]["files"]
    chunks = []
    web = None
    try:
        for chunk in stream_reply(config, history):
            if isinstance(chunk, dict):  # sources from web search
                web = chunk
                continue
            chunks.append(chunk)
            yield line(type="chunk", text=chunk)
            if should_stop():  # keep what has been written so far
                break
    except ChatError as error:
        yield line(type="error", message=str(error))
        return

    # Saved only after a successful reply, so failed requests leave no empty chats.
    answer = "".join(chunks)
    message_id = None
    try:
        if conversation_id is None:
            existing = [chat["title"] for chat in db.list_conversations(user_id)]
            short = " ".join(question.split())[:MAX_TITLE_LENGTH]
            title = make_title(config, question, answer) if auto_title else short
            title = _unique_title(title, existing)
            conversation_id = db.create_conversation(user_id, title, project_id)
        message_id = db.add_exchange(
            user_id, conversation_id, question, answer, files, web, replace_from
        )
    except sqlite3.Error:
        logger.exception("Could not save the reply")
    if message_id:
        question_saved, answer_saved = db.get_messages(user_id, conversation_id)[-2:]
        yield line(
            type="done",
            conversation_id=conversation_id,
            message_id=message_id,
            question_id=question_saved["id"],
            files=question_saved["files"],
            sources=answer_saved["sources"],
            has_suggestions=answer_saved["has_suggestions"],
        )
    else:
        yield line(type="error", message="The reply could not be saved.")


app = create_app()
