"""Registration and login. Passwords are stored only as bcrypt hashes."""

import re

import bcrypt

from backend.database import Database

USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_]{2,29}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt cannot hash anything longer

# Checked when the username does not exist, so both failures take similar time.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt())


class AuthError(Exception):
    """Error whose message is safe to show to users."""


def register(db: Database, username: str, password: str) -> dict:
    """Create an account and return {"id", "username"}."""
    username = username.strip()
    if not username or not password:
        raise AuthError("Enter a username and a password.")
    if not USERNAME_PATTERN.fullmatch(username):
        raise AuthError(
            "Username must be 3-30 letters, numbers, or underscores, "
            "and start with a letter or number."
        )
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise AuthError("Password is too long. Use a shorter one.")

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    user_id = db.create_user(username, password_hash)
    if user_id is None:
        raise AuthError("That username is taken. Choose another one.")
    return {"id": user_id, "username": username}


def log_in(db: Database, username: str, password: str) -> dict:
    """Return {"id", "username"} if the credentials are correct."""
    username = username.strip()
    if not username or not password:
        raise AuthError("Enter a username and a password.")

    user = db.get_user(username)
    stored = user["password_hash"].encode() if user else _DUMMY_HASH
    encoded = password.encode()
    valid = len(encoded) <= MAX_PASSWORD_BYTES and bcrypt.checkpw(encoded, stored)
    if not user or not valid:
        raise AuthError("Wrong username or password.")
    return {"id": user["id"], "username": user["username"]}
