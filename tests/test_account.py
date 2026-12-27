"""Email login, unique titles, and deleting several chats."""

from fastapi.testclient import TestClient

from tests.test_api import send, server, sign_up  # noqa: F401


def log_in(server, identifier):  # noqa: F811
    body = {"username": identifier, "password": "password123"}
    return TestClient(server).post("/api/login", json=body)


def test_log_in_with_email_or_username(server):  # noqa: F811
    sign_up(server, "alice")
    assert log_in(server, "Alice@Example.com").json()["username"] == "alice"
    assert log_in(server, "alice").status_code == 200
    assert log_in(server, "nobody@example.com").status_code == 400


def test_email_is_required_valid_and_unique(server):  # noqa: F811
    sign_up(server, "alice")
    client = TestClient(server)
    for email in ("", "not-an-email", "ALICE@example.com"):
        body = {"username": "bob", "password": "password123", "email": email}
        assert client.post("/api/register", json=body).status_code == 400


def test_titles_are_never_duplicated(server):  # noqa: F811
    client = sign_up(server, "alice")
    for _ in range(3):
        send(client, "Hi")  # the fake title is always "Greeting"
    titles = [chat["title"] for chat in client.get("/api/conversations").json()]
    assert sorted(titles) == ["Greeting", "Greeting (2)", "Greeting (3)"]


def test_delete_several_chats_only_own(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    mine = [send(alice, "Hi")[-1]["conversation_id"] for _ in range(2)]
    theirs = send(bob, "Hi")[-1]["conversation_id"]
    result = alice.post("/api/conversations/delete", json={"ids": mine + [theirs]})
    assert result.json() == {"deleted": 2}
    assert alice.get("/api/conversations").json() == []
    assert len(bob.get("/api/conversations").json()) == 1
