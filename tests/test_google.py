"""Sign in with Google. Google itself is replaced by fakes."""

import base64
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import google_auth
from tests.test_api import server, sign_up  # noqa: F401

START = "/api/auth/google/start"
CALLBACK = "/api/auth/google/callback"


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(app_module, "load_google_keys", lambda: ("client-id", "secret"))


def google_as(monkeypatch, sub, email):
    identity = {"sub": sub, "email": email}
    monkeypatch.setattr(google_auth, "fetch_identity", lambda *args: identity)


def finish(client):
    """Go to Google and come back. Return where the app sends the browser."""
    url = client.get(START, follow_redirects=False).headers["location"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    params = {"state": state, "code": "abc"}
    return client.get(CALLBACK, params=params, follow_redirects=False).headers["location"]


def test_new_google_user_gets_an_account_once(server, monkeypatch):  # noqa: F811
    google_as(monkeypatch, "1", "dina.sari@gmail.com")
    first, second = TestClient(server), TestClient(server)
    assert finish(first) == "/"
    assert finish(second) == "/"
    assert first.get("/api/me").json() == second.get("/api/me").json()
    assert first.get("/api/me").json()["username"] == "dinasari"
    assert first.get("/api/me").json()["google"] is True
    assert first.get("/api/me").json()["has_password"] is False


def test_matching_email_is_not_taken_over_but_can_be_connected(server, monkeypatch):  # noqa: F811
    owner = sign_up(server, "alice")
    google_as(monkeypatch, "2", "alice@example.com")
    stranger = TestClient(server)
    assert finish(stranger) == "/?google=exists"
    assert stranger.get("/api/me").status_code == 401

    assert finish(owner) == "/"  # logged in, so this connects Google
    again = TestClient(server)
    assert finish(again) == "/"
    assert again.get("/api/me").json()["username"] == "alice"


def test_callback_needs_the_state_of_the_same_browser(server, monkeypatch):  # noqa: F811
    google_as(monkeypatch, "3", "eve@gmail.com")
    url = TestClient(server).get(START, follow_redirects=False).headers["location"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    other = TestClient(server)
    response = other.get(CALLBACK, params={"state": state, "code": "x"}, follow_redirects=False)
    assert response.headers["location"] == "/?google=failed"
    assert other.get("/api/me").status_code == 401


def test_without_keys_it_explains(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app_module, "load_google_keys", lambda: None)
    response = TestClient(server).get(START, follow_redirects=False)
    assert response.headers["location"] == "/?google=unset"


def token(**changes):
    claims = {
        "iss": "https://accounts.google.com", "aud": "client-id", "sub": "9",
        "email": "A@Gmail.com", "email_verified": True, "nonce": "n",
        "exp": time.time() + 60,
    } | changes
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


def test_id_token_claims_are_checked():
    assert google_auth.read_identity(token(), "client-id", "n") == {"sub": "9", "email": "a@gmail.com"}
    for changes in ({"aud": "other"}, {"nonce": "x"}, {"exp": 1}, {"email_verified": False},
                    {"iss": "https://evil.example"}):
        with pytest.raises(google_auth.GoogleError):
            google_auth.read_identity(token(**changes), "client-id", "n")


def test_google_only_account_is_deleted_by_typing_the_username(server, monkeypatch):  # noqa: F811
    google_as(monkeypatch, "7", "noor@gmail.com")
    client = TestClient(server)
    finish(client)
    assert client.post("/api/me/delete", json={"confirm": "wrong"}).status_code == 400
    assert client.post("/api/me/delete", json={"confirm": "noor"}).status_code == 200
    assert client.get("/api/me").status_code == 401
