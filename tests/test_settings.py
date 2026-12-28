"""Settings, password reset, two-step verification, devices, and export."""

import re
import time

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import emailer, totp
from tests.test_api import send, server, sign_up  # noqa: F401


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(emailer, "send_email", lambda to, subject, text: sent.append((to, text)))
    return sent


def last_code(outbox):
    return re.search(r"\d{6}", outbox[-1][1]).group()


def log_in(server, password, **extra):  # noqa: F811
    client = TestClient(server)
    body = {"username": "alice", "password": password} | extra
    return client, client.post("/api/login", json=body)


def test_settings_are_saved_and_shape_the_prompt(server, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(app_module, "stream_reply",
                        lambda config, history: seen.append(config.system_prompt) or iter(["ok"]))
    monkeypatch.setattr(app_module, "make_title", lambda *args: "made by Gemini")
    client = sign_up(server, "alice")
    settings = client.get("/api/me").json()["settings"]
    settings |= {"instructions": "Use pirate words.", "tone": "formal", "auto_title": False}
    assert client.put("/api/me/settings", json=settings).status_code == 200
    send(client, "my own title")
    assert "Use pirate words." in seen[0] and "formal" in seen[0]
    assert client.get("/api/conversations").json()[0]["title"] == "my own title"
    assert client.put("/api/me/settings", json=settings | {"theme": "neon"}).status_code == 422


def test_forgot_password(server, outbox):  # noqa: F811
    old = sign_up(server, "alice")
    anyone = TestClient(server)
    email = {"email": "alice@example.com"}
    assert anyone.post("/api/password/forgot", json={"email": "no@example.com"}).json() == {"ok": True}
    assert outbox == []
    assert anyone.post("/api/password/forgot", json=email).json() == {"ok": True}
    body = email | {"code": last_code(outbox), "password": "brand-new-password"}
    assert anyone.post("/api/password/reset", json=body | {"code": "000000x"}).status_code == 400
    assert anyone.post("/api/password/reset", json=body).status_code == 200
    assert anyone.post("/api/password/reset", json=body).status_code == 400  # used up
    assert old.get("/api/me").status_code == 401
    assert log_in(server, "brand-new-password")[1].status_code == 200


def test_a_code_stops_working_after_five_wrong_tries(server, outbox):  # noqa: F811
    client = sign_up(server, "alice")
    client.post("/api/me/code")
    code = last_code(outbox)
    wrong = "111111" if code != "111111" else "222222"
    for _ in range(5):
        assert client.post("/api/me/email/verify", json={"code": wrong}).status_code == 400
    assert client.post("/api/me/email/verify", json={"code": code}).status_code == 400


def test_changing_email_needs_the_password(server, outbox):  # noqa: F811
    client = sign_up(server, "alice")
    body = {"email": "new@example.com", "confirm": "wrong"}
    assert client.put("/api/me/email", json=body).status_code == 400
    assert client.put("/api/me/email", json=body | {"confirm": "password123"}).status_code == 200
    client.post("/api/me/code")
    assert client.post("/api/me/email/verify", json={"code": last_code(outbox)}).status_code == 200
    assert client.get("/api/me").json()["email_verified"] is True


def test_two_step_verification(server):  # noqa: F811
    client = sign_up(server, "alice")
    secret = client.post("/api/me/2fa/setup", json={"confirm": "password123"}).json()["secret"]
    assert client.get("/api/me/2fa/qr").headers["content-type"] == "image/png"
    step = int(time.time()) // 30
    enabled = client.post("/api/me/2fa/enable", json={"code": totp.code_at(secret, step)})
    recovery = enabled.json()["recovery_codes"]
    assert client.get("/api/me/2fa/qr").status_code == 404

    other, response = log_in(server, "password123")
    assert response.json() == {"need_code": True}
    assert other.get("/api/me").status_code == 401
    assert log_in(server, "password123", code="12")[1].status_code == 400
    # The code used to switch it on cannot be used again, the next one can.
    assert log_in(server, "password123", code=totp.code_at(secret, step))[1].status_code == 400
    assert log_in(server, "password123", code=totp.code_at(secret, step + 1))[1].status_code == 200
    assert log_in(server, "password123", code=recovery[0])[1].status_code == 200
    assert log_in(server, "password123", code=recovery[0])[1].status_code == 400


def test_devices_and_logout_everywhere(server):  # noqa: F811
    client = sign_up(server, "alice")
    other = log_in(server, "password123")[0]
    devices = client.get("/api/me/sessions").json()
    assert [d["current"] for d in devices].count(True) == 1 and len(devices) == 2
    theirs = next(d for d in devices if not d["current"])
    bob = sign_up(server, "bob")
    assert bob.delete(f"/api/me/sessions/{theirs['id']}").status_code == 404
    assert client.delete(f"/api/me/sessions/{theirs['id']}").status_code == 200
    assert other.get("/api/me").status_code == 401
    client.post("/api/me/sessions/logout-all")
    assert client.get("/api/me").status_code == 401


def test_export_and_delete_all_chats_touch_only_your_own(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    send(alice, "apple")
    send(bob, "banana")
    text = alice.get("/api/me/export?format=md").text
    assert "apple" in text and "banana" not in text
    assert alice.get("/api/me/export?format=json").json()[0]["messages"][0]["content"] == "apple"
    assert alice.delete("/api/me/chats").json() == {"deleted": 1}
    assert len(bob.get("/api/conversations").json()) == 1


def test_profile(server):  # noqa: F811
    alice = sign_up(server, "alice")
    sign_up(server, "bob")
    assert alice.put("/api/me/username", json={"username": "bob"}).status_code == 400
    assert alice.put("/api/me/username", json={"username": "alicia"}).status_code == 200
    assert alice.get("/api/me").json()["username"] == "alicia"
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    assert alice.put("/api/me/avatar", json={"data": png}).status_code == 200
    assert alice.get("/api/me/avatar").headers["content-type"] == "image/png"
    assert alice.put("/api/me/avatar", json={"data": "aGVsbG8="}).status_code == 400
