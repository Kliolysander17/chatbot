"""Settings, profile, security, and data routes for the logged-in user."""

import base64
import io
import json
import secrets
from collections.abc import Callable
from typing import Literal

import segno
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import auth, emailer, totp
from backend.database import Database
from backend.files import FileError, read_files
from backend.ratelimit import Attempts

MAX_AVATAR_BYTES = 300 * 1024


class Settings(BaseModel):
    nickname: str = Field(default="", max_length=40)
    avatar_color: Literal["default", "lavender", "peach", "teal", "pink", "ochre"] = "default"
    theme: Literal["system", "light", "dark"] = "system"
    text_size: Literal["small", "medium", "large"] = "medium"
    width: Literal["narrow", "medium", "wide"] = "medium"
    sidebar: Literal["open", "closed"] = "open"
    reduce_motion: bool = False
    instructions: str = Field(default="", max_length=2000)
    length: Literal["default", "short", "detailed"] = "default"
    tone: Literal["default", "casual", "formal"] = "default"
    language: Literal["auto", "en", "id"] = "auto"
    web_search: bool = False
    enter_sends: bool = True
    auto_scroll: bool = True
    auto_title: bool = True
    voice: str = Field(default="", max_length=200)
    rate: float = Field(default=1.0, ge=0.5, le=2.0)
    delete_after_days: Literal[0, 30, 90, 365] = 0


def load_settings(db: Database, user_id: int) -> Settings:
    try:
        return Settings.model_validate_json(db.get_settings(user_id) or "{}")
    except ValueError:
        return Settings()


class Username(BaseModel):
    username: str = Field(max_length=200)


class Picture(BaseModel):
    data: str = Field(max_length=500_000)  # base64


class NewPassword(BaseModel):
    current: str = Field(default="", max_length=200)
    new: str = Field(max_length=200)


class NewEmail(BaseModel):
    email: str = Field(max_length=300)
    confirm: str = Field(default="", max_length=200)


class Confirmation(BaseModel):
    confirm: str = Field(max_length=200)  # password or emailed code


class Code(BaseModel):
    code: str = Field(max_length=40)


class ConfirmationAndCode(Confirmation):
    code: str = Field(max_length=40)


class Forgot(BaseModel):
    email: str = Field(max_length=300)


class Reset(Forgot):
    code: str = Field(max_length=40)
    password: str = Field(max_length=200)


TOO_MANY = "Too many attempts. Try again in 15 minutes."


def send_code(db: Database, attempts: Attempts, tasks: BackgroundTasks,
              user_id: int, email: str, purpose: str) -> bool:
    """Email a 6-digit code. False if too many were sent recently."""
    key = f"send:{email}"
    if attempts.blocked(key, 3):
        return False
    attempts.fail(key)
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.save_code(user_id, purpose, email, auth.hash_token(code))
    tasks.add_task(emailer.send_email, email, "Your Stod code",
                   f"Your Stod code is {code}. It works for 15 minutes.")
    return True


def second_step_ok(db: Database, user_id: int, code: str) -> bool:
    """Check an authenticator code or an unused recovery code."""
    state = db.get_two_factor(user_id)
    code = code.strip().replace(" ", "").lower()
    step = totp.matching_step(state["secret"], code, state["last_step"])
    if step is not None:
        db.set_totp_step(user_id, step)
        return True
    return db.use_recovery_code(user_id, auth.hash_token(code))


def account_routes(db: Database, attempts: Attempts, current_user: Callable,
                   sign_in: Callable, cookie_name: str) -> APIRouter:
    router = APIRouter()

    def password_or_code(user_id: int, value: str, allow: str | None = None) -> None:
        """Make sure it is really the account owner before a sensitive change."""
        key = f"confirm:{user_id}"
        if attempts.blocked(key, 5):
            raise HTTPException(429, TOO_MANY)
        email = db.get_email(user_id)
        ok = (
            auth.password_matches(db, user_id, value)
            or (allow is not None and value == allow)
            or (email is not None and db.use_code(user_id, "confirm", email, auth.hash_token(value.strip())))
        )
        if not ok:
            attempts.fail(key)
            raise HTTPException(400, "Wrong password or code.")
        attempts.clear(key)

    @router.get("/api/me")
    def me(user: dict = Depends(current_user)):
        account = db.get_account(user["id"])
        return user | account | {"settings": load_settings(db, user["id"]).model_dump()}

    @router.put("/api/me/settings")
    def save_settings(body: Settings, user: dict = Depends(current_user)):
        db.set_settings(user["id"], body.model_dump_json())
        return body

    @router.put("/api/me/username")
    def rename(body: Username, user: dict = Depends(current_user)):
        username = body.username.strip()
        if not auth.USERNAME_PATTERN.fullmatch(username):
            raise HTTPException(400, "Use 3-30 letters, numbers, or underscores.")
        if not db.rename_user(user["id"], username):
            raise HTTPException(400, "That username is taken.")
        return {"username": username}

    @router.put("/api/me/avatar")
    def set_avatar(body: Picture, user: dict = Depends(current_user)):
        try:
            file = read_files([("avatar.png", body.data)])[0]
        except FileError as error:
            raise HTTPException(400, str(error)) from error
        if not file["mime_type"].startswith("image/") or len(file["data"]) > MAX_AVATAR_BYTES:
            raise HTTPException(400, "Choose a smaller PNG, JPG, or WebP picture.")
        db.set_avatar(user["id"], file["data"], file["mime_type"])
        return {"ok": True}

    @router.delete("/api/me/avatar")
    def remove_avatar(user: dict = Depends(current_user)):
        db.set_avatar(user["id"], None, None)
        return {"ok": True}

    @router.get("/api/me/avatar")
    def avatar(user: dict = Depends(current_user)):
        picture = db.get_avatar(user["id"])
        if picture is None:
            raise HTTPException(404, "No picture.")
        return Response(picture[0], media_type=picture[1])

    # ---- password and email ----

    @router.put("/api/me/password")
    def change_password(body: NewPassword, request: Request, response: Response, user: dict = Depends(current_user)):
        try:
            password_hash = auth.hash_password(body.new)  # before a code is used up
        except auth.AuthError as error:
            raise HTTPException(400, str(error)) from error
        if auth.has_password(db, user["id"]) or body.current:
            password_or_code(user["id"], body.current)
        db.set_password_hash(user["id"], password_hash)
        sign_in(request, response, user)  # other devices are logged out, this one stays
        return {"ok": True}

    @router.put("/api/me/email")
    def set_email(body: NewEmail, user: dict = Depends(current_user)):
        try:
            email = auth.clean_email(body.email)
        except auth.AuthError as error:
            raise HTTPException(400, str(error)) from error
        if db.get_email(user["id"]) or auth.has_password(db, user["id"]):
            password_or_code(user["id"], body.confirm)
        if not db.set_email(user["id"], email):
            raise HTTPException(400, "That email cannot be used.")
        return {"ok": True}

    @router.post("/api/me/code")
    def email_me_a_code(tasks: BackgroundTasks, user: dict = Depends(current_user)):
        email = db.get_email(user["id"])
        if email is None:
            raise HTTPException(400, "Add an email address first.")
        if not send_code(db, attempts, tasks, user["id"], email, "confirm"):
            raise HTTPException(429, TOO_MANY)
        return {"ok": True}

    @router.post("/api/me/email/verify")
    def verify_email(body: Code, user: dict = Depends(current_user)):
        email = db.get_email(user["id"])
        if email is None or not db.use_code(user["id"], "confirm", email, auth.hash_token(body.code.strip())):
            raise HTTPException(400, "Wrong or expired code.")
        db.mark_email_verified(user["id"])
        return {"ok": True}

    @router.post("/api/password/forgot")
    def forgot(body: Forgot, request: Request, tasks: BackgroundTasks):
        address = request.client.host if request.client else "unknown"
        if attempts.blocked(f"forgot:{address}", 10):
            raise HTTPException(429, TOO_MANY)
        attempts.fail(f"forgot:{address}")
        email = body.email.strip().lower()
        account = db.get_user_by_email(email)
        if account:
            send_code(db, attempts, tasks, account["id"], email, "reset")
        # The same answer either way, so nobody can test which emails have accounts.
        return {"ok": True}

    @router.post("/api/password/reset")
    def reset(body: Reset, request: Request):
        address = request.client.host if request.client else "unknown"
        if attempts.blocked(f"reset:{address}", 10):
            raise HTTPException(429, TOO_MANY)
        try:
            password_hash = auth.hash_password(body.password)
        except auth.AuthError as error:
            raise HTTPException(400, str(error)) from error
        email = body.email.strip().lower()
        account = db.get_user_by_email(email)
        if not account or not db.use_code(account["id"], "reset", email, auth.hash_token(body.code.strip())):
            attempts.fail(f"reset:{address}")
            raise HTTPException(400, "Wrong or expired code.")
        db.set_password_hash(account["id"], password_hash)
        db.mark_email_verified(account["id"])
        return {"ok": True}

    # ---- Google, devices, two-step verification ----

    @router.post("/api/me/google/disconnect")
    def disconnect_google(body: Confirmation, user: dict = Depends(current_user)):
        if not auth.has_password(db, user["id"]):
            raise HTTPException(400, "Set a password first, or you could not log in again.")
        password_or_code(user["id"], body.confirm)
        db.unlink_google(user["id"])
        return {"ok": True}

    def token_hash(request: Request) -> str:
        return auth.hash_token(request.cookies.get(cookie_name, ""))

    @router.get("/api/me/sessions")
    def sessions(request: Request, user: dict = Depends(current_user)):
        mine = token_hash(request)
        return [
            {key: row[key] for key in ("id", "user_agent", "created_at", "last_seen")}
            | {"current": row["token_hash"] == mine}
            for row in db.list_sessions(user["id"])
        ]

    @router.delete("/api/me/sessions/{session_id}")
    def end_session(session_id: int, user: dict = Depends(current_user)):
        if not db.delete_session_by_id(user["id"], session_id):
            raise HTTPException(404, "Device not found.")
        return {"ok": True}

    @router.post("/api/me/sessions/logout-all")
    def log_out_everywhere(response: Response, user: dict = Depends(current_user)):
        db.delete_all_sessions(user["id"])
        response.delete_cookie(cookie_name)
        return {"ok": True}

    @router.post("/api/me/2fa/setup")
    def two_factor_setup(body: Confirmation, user: dict = Depends(current_user)):
        if db.get_two_factor(user["id"])["enabled"]:
            raise HTTPException(400, "Two-step verification is already on.")
        password_or_code(user["id"], body.confirm)
        secret = totp.new_secret()
        db.set_two_factor(user["id"], secret, False, [])
        return {"secret": secret}

    @router.get("/api/me/2fa/qr")
    def two_factor_qr(user: dict = Depends(current_user)):
        state = db.get_two_factor(user["id"])
        if not state["secret"] or state["enabled"]:  # shown only during setup
            raise HTTPException(404, "Not found.")
        picture = io.BytesIO()
        segno.make(totp.setup_url(state["secret"], user["username"])).save(
            picture, kind="png", scale=5, border=3
        )
        return Response(picture.getvalue(), media_type="image/png")

    @router.post("/api/me/2fa/enable")
    def two_factor_enable(body: Code, user: dict = Depends(current_user)):
        state = db.get_two_factor(user["id"])
        step = state["secret"] and totp.matching_step(state["secret"], body.code.strip())
        if state["enabled"] or not step:
            raise HTTPException(400, "That code is not right. Check the time on your phone.")
        codes = [secrets.token_hex(5) for _ in range(8)]
        db.set_two_factor(user["id"], state["secret"], True, [auth.hash_token(c) for c in codes])
        db.set_totp_step(user["id"], step)
        return {"recovery_codes": codes}

    @router.post("/api/me/2fa/disable")
    def two_factor_disable(body: ConfirmationAndCode, user: dict = Depends(current_user)):
        if not db.get_two_factor(user["id"])["enabled"]:
            raise HTTPException(400, "Two-step verification is off.")
        password_or_code(user["id"], body.confirm)
        if not second_step_ok(db, user["id"], body.code):
            attempts.fail(f"confirm:{user['id']}")
            raise HTTPException(400, "That authenticator code is not right.")
        db.set_two_factor(user["id"], None, False, [])
        return {"ok": True}

    # ---- data ----

    @router.get("/api/me/ratings")
    def ratings(user: dict = Depends(current_user)):
        return [
            {"value": value, "text": item["content"][:200], "note": item["note"]}
            for value in (1, -1)
            for item in db.get_rated_answers(user["id"], value, limit=20)
        ]

    @router.delete("/api/me/ratings")
    def reset_ratings(user: dict = Depends(current_user)):
        db.clear_ratings(user["id"])
        return {"ok": True}

    @router.get("/api/me/export")
    def export(format: Literal["md", "json"] = "md", user: dict = Depends(current_user)):
        chats = [
            {
                "title": chat["title"],
                "messages": [
                    {
                        "role": message["role"],
                        "content": message["content"],
                        "files": [file["name"] for file in message["files"]],
                    }
                    for message in db.get_messages(user["id"], chat["id"])
                ],
            }
            for chat in db.list_conversations(user["id"])
        ]
        if format == "json":
            text, kind = json.dumps(chats, indent=2, ensure_ascii=False), "application/json"
        else:
            parts = []
            for chat in chats:
                parts.append(f"# {chat['title']}")
                for message in chat["messages"]:
                    who = "You" if message["role"] == "user" else "Stod"
                    files = f" (files: {', '.join(message['files'])})" if message["files"] else ""
                    parts.append(f"## {who}{files}\n\n{message['content']}")
            text, kind = "\n\n".join(parts) + "\n", "text/markdown"
        headers = {"Content-Disposition": f'attachment; filename="stod-chats.{format}"'}
        return Response(text, media_type=kind, headers=headers)

    @router.delete("/api/me/chats")
    def delete_all_chats(user: dict = Depends(current_user)):
        ids = [chat["id"] for chat in db.list_conversations(user["id"])]
        return {"deleted": db.delete_conversations(user["id"], ids) if ids else 0}

    @router.post("/api/me/delete")
    def delete_account(body: Confirmation, response: Response, user: dict = Depends(current_user)):
        # Without a password, typing the username is enough.
        name = None if auth.has_password(db, user["id"]) else user["username"]
        password_or_code(user["id"], body.confirm, allow=name)
        db.delete_user(user["id"])
        response.delete_cookie(cookie_name)
        return {"ok": True}

    return router
