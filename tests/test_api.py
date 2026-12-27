"""Tests for the web API. The real Gemini API is never called."""

import json

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.config import Config
from backend.database import Database
from backend.gemini_client import ChatError


@pytest.fixture
def server(tmp_path, monkeypatch):
    config = Config(api_key="fake", model="fake", system_prompt="")
    monkeypatch.setattr(app_module, "load_config", lambda: config)
    monkeypatch.setattr(app_module, "stream_reply", lambda config, history: iter(["Hel", "lo"]))
    monkeypatch.setattr(app_module, "make_title", lambda config, question, answer: "Greeting")
    return app_module.create_app(Database(tmp_path / "test.db"))


def sign_up(server, username):
    client = TestClient(server)
    account = {"username": username, "password": "password123", "email": f"{username}@example.com"}
    response = client.post("/api/register", json=account)
    assert response.status_code == 200
    return client


def send(client, message, conversation_id=None):
    response = client.post(
        "/api/chat", json={"message": message, "conversation_id": conversation_id}
    )
    return [json.loads(line) for line in response.text.splitlines()]


def test_login_cookie_and_logout(server):
    client = sign_up(server, "alice")
    cookie = client.cookies["session"]
    assert client.get("/api/me").json()["username"] == "alice"
    client.post("/api/logout")
    client.cookies.set("session", cookie)  # an old cookie must stop working
    assert client.get("/api/me").status_code == 401


def test_chat_is_streamed_saved_and_titled(server):
    client = sign_up(server, "alice")
    events = send(client, "Hi")
    assert [event["type"] for event in events] == ["chunk", "chunk", "done"]
    chat_id = events[-1]["conversation_id"]
    assert client.get("/api/conversations").json() == [{"id": chat_id, "title": "Greeting", "project_id": None}]
    assert client.get(f"/api/conversations/{chat_id}/messages").json()[1]["content"] == "Hello"


def test_users_cannot_reach_each_others_chats(server):
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    chat_id = send(alice, "secret")[-1]["conversation_id"]
    url = f"/api/conversations/{chat_id}"
    assert bob.get("/api/conversations").json() == []
    assert bob.get(f"{url}/messages").status_code == 404
    assert bob.patch(url, json={"title": "x"}).status_code == 404
    assert bob.delete(url).status_code == 404
    response = bob.post("/api/chat", json={"message": "x", "conversation_id": chat_id})
    assert response.status_code == 404


def test_failed_reply_saves_nothing(server, monkeypatch):
    def fail(config, history):
        raise ChatError("Gemini quota exceeded.")
        yield

    monkeypatch.setattr(app_module, "stream_reply", fail)
    client = sign_up(server, "alice")
    assert send(client, "Hi") == [{"type": "error", "message": "Gemini quota exceeded."}]
    assert client.get("/api/conversations").json() == []


def test_requests_from_other_sites_are_blocked(server):
    client = sign_up(server, "alice")
    response = client.post("/api/logout", headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert client.get("/api/me").status_code == 200


def test_empty_question_and_logged_out_access(server):
    client = sign_up(server, "alice")
    assert client.post("/api/chat", json={"message": "   "}).status_code == 400
    assert TestClient(server).get("/api/conversations").status_code == 401
