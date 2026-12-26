"""Search and rating-based preferences."""

from backend import app as app_module
from tests.test_api import send, server, sign_up  # noqa: F401


def test_search_finds_only_own_chats(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    send(alice, "photosynthesis basics")
    assert len(alice.get("/api/search", params={"q": "PHOTOSYN"}).json()) == 1
    assert bob.get("/api/search", params={"q": "photosyn"}).json() == []
    assert alice.get("/api/search", params={"q": "%"}).json() == []  # not a wildcard


def test_ratings_shape_only_that_users_answers(server, monkeypatch):  # noqa: F811
    prompts = []

    def fake_reply(config, history):
        prompts.append(config.system_prompt)
        yield "A very long answer"

    monkeypatch.setattr(app_module, "stream_reply", fake_reply)
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    message_id = send(alice, "Hi")[-1]["message_id"]
    alice.put(f"/api/messages/{message_id}/feedback", json={"value": -1, "note": "too long"})
    send(alice, "Again")
    send(bob, "Hi")
    assert "too long" in prompts[1]
    assert "too long" not in prompts[2]
