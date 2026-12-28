"""Registration and login. Passwords are stored only as bcrypt hashes."""

import hashlib
import re
import secrets
import time

import bcrypt

from backend.database import Database

USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_]{2,29}")
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt cannot hash anything longer
SESSION_SECONDS = 7 * 24 * 60 * 60

# Checked when the username does not exist, so both failures take similar time.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt())
NO_PASSWORD = "!"  # stored for accounts that only use Google


class AuthError(Exception):
    """Error whose message is safe to show to users."""


def clean_email(email: str) -> str:
    """Return the email in lower case, or raise if it does not look like one."""
    email = email.strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise AuthError("Enter a valid email address.")
    return email


def hash_password(password: str) -> str:
    """Check the password rules, then return its bcrypt hash."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise AuthError("Password is too long. Use a shorter one.")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def has_password(db: Database, user_id: int) -> bool:
    return db.get_password_hash(user_id) != NO_PASSWORD


def password_matches(db: Database, user_id: int, password: str) -> bool:
    stored = db.get_password_hash(user_id)
    encoded = password.encode()
    if stored in (None, NO_PASSWORD) or len(encoded) > MAX_PASSWORD_BYTES:
        return False
    return bcrypt.checkpw(encoded, stored.encode())


def register(db: Database, username: str, password: str, email: str = "") -> dict:
    """Create an account and return {"id", "username"}."""
    username = username.strip()
    if not username or not password:
        raise AuthError("Enter a username and a password.")
    if not USERNAME_PATTERN.fullmatch(username):
        raise AuthError(
            "Username must be 3-30 letters, numbers, or underscores, "
            "and start with a letter or number."
        )
    password_hash = hash_password(password)
    email = clean_email(email) if email.strip() else None
    user_id = db.create_user(username, password_hash, email)
    if user_id is None:
        raise AuthError("That username or email is taken.")
    return {"id": user_id, "username": username}


def log_in(db: Database, username: str, password: str) -> dict:
    """Return {"id", "username"} if the credentials are correct."""
    username = username.strip()
    if not username or not password:
        raise AuthError("Enter a username and a password.")

    # Usernames cannot contain "@", so that means an email was typed.
    if "@" in username:
        user = db.get_user_by_email(username.lower())
    else:
        user = db.get_user(username)
    usable = user is not None and user["password_hash"] != NO_PASSWORD
    stored = user["password_hash"].encode() if usable else _DUMMY_HASH
    encoded = password.encode()
    valid = len(encoded) <= MAX_PASSWORD_BYTES and bcrypt.checkpw(encoded, stored)
    if not usable or not valid:
        raise AuthError("Wrong username or password.")
    return {"id": user["id"], "username": user["username"]}


def google_log_in(db: Database, sub: str, email: str, link_to: int | None = None) -> dict:
    """Return the account for a Google identity, creating or connecting one.

    link_to is the logged-in user who chose "Connect Google". An existing account
    is never connected just because its email matches: our emails are not
    verified, so someone else could have registered with that address.
    """
    user = db.get_user_by_google(sub)
    if link_to is not None:
        if user and user["id"] == link_to:
            return user
        if user or not db.link_google(link_to, sub, email):
            raise AuthError("taken")
        return db.get_user_by_google(sub)
    if user:
        return user
    if db.get_user_by_email(email):
        raise AuthError("exists")

    base = re.sub(r"[^A-Za-z0-9_]", "", email.split("@")[0]).lstrip("_")[:24]
    if len(base) < 3:
        base = "user"
    username, number = base, 1
    while db.get_user(username):
        number += 1
        username = f"{base}{number}"
    user_id = db.create_user(username, NO_PASSWORD, email)
    if user_id is None or not db.link_google(user_id, sub, email):
        raise AuthError("failed")
    return {"id": user_id, "username": username}


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Database, user_id: int, user_agent: str = "") -> str:
    """Return a random login token. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    db.add_session(hash_token(token), user_id, int(time.time()) + SESSION_SECONDS, user_agent[:300])
    return token


def session_user(db: Database, token: str) -> dict | None:
    return db.get_session_user(hash_token(token), int(time.time()))


def end_session(db: Database, token: str) -> None:
    db.delete_session(hash_token(token))
