"""Password changes, account deletion, and the login limit."""

from fastapi.testclient import TestClient

from tests.test_api import send, server, sign_up  # noqa: F401


def log_in(server, password, username="alice"):  # noqa: F811
    body = {"username": username, "password": password}
    return TestClient(server).post("/api/login", json=body)


def test_login_is_blocked_after_five_failures(server):  # noqa: F811
    sign_up(server, "alice")
    for _ in range(5):
        assert log_in(server, "wrong-password").status_code == 400
    assert log_in(server, "password123").status_code == 429


def test_change_password_logs_out_other_devices(server):  # noqa: F811
    here = sign_up(server, "alice")
    there = TestClient(server)
    there.post("/api/login", json={"username": "alice", "password": "password123"})
    body = {"current": "wrong-password", "new": "another-password"}
    assert here.put("/api/me/password", json=body).status_code == 400
    body["current"] = "password123"
    assert here.put("/api/me/password", json=body).status_code == 200
    assert here.get("/api/me").status_code == 200
    assert there.get("/api/me").status_code == 401
    assert log_in(server, "another-password").status_code == 200


def test_delete_account_needs_the_password_and_removes_data(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    send(alice, "hi")
    send(bob, "hi")
    assert alice.post("/api/me/delete", json={"confirm": "nope"}).status_code == 400
    assert alice.post("/api/me/delete", json={"confirm": "password123"}).status_code == 200
    assert alice.get("/api/me").status_code == 401
    assert log_in(server, "password123").status_code == 400
    assert len(bob.get("/api/conversations").json()) == 1


def test_hosted_domain_is_allowed(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "demo.onrender.com")
    from backend.app import allowed_hosts

    assert "demo.onrender.com" in allowed_hosts()
    assert "evil.example" not in allowed_hosts()
