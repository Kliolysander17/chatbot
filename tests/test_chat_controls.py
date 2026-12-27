"""Stop, regenerate, and edit."""

import json

from backend import app as app_module
from tests.test_api import send, server, sign_up  # noqa: F401


def post(client, **body):
    response = client.post("/api/chat", json=body)
    return [json.loads(line) for line in response.text.splitlines()]


def messages(client, chat_id):
    return client.get(f"/api/conversations/{chat_id}/messages").json()


def test_editing_replaces_that_question_and_what_follows(server):  # noqa: F811
    client = sign_up(server, "alice")
    first = send(client, "one")[-1]
    chat_id = first["conversation_id"]
    send(client, "two", chat_id)
    events = post(client, message="changed", conversation_id=chat_id, replace_from=first["question_id"])
    assert events[-1]["type"] == "done"
    assert [m["content"] for m in messages(client, chat_id)] == ["changed", "Hello"]


def test_only_your_own_question_can_be_replaced(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    mine = send(alice, "mine")[-1]
    theirs = send(bob, "theirs")[-1]
    body = {"message": "x", "conversation_id": theirs["conversation_id"], "replace_from": mine["question_id"]}
    assert bob.post("/api/chat", json=body).status_code == 404
    assert len(messages(alice, mine["conversation_id"])) == 2


def test_stop_keeps_the_partial_answer(server):  # noqa: F811
    client = sign_up(server, "alice")
    assert client.post("/api/chat/stop", json={"request_id": "r1"}).status_code == 200
    events = post(client, message="Hi", request_id="r1")
    assert [e["type"] for e in events] == ["chunk", "done"]
    assert messages(client, events[-1]["conversation_id"])[1]["content"] == "Hel"


def test_one_user_cannot_stop_another(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    bob.post("/api/chat/stop", json={"request_id": "r1"})
    assert [e["type"] for e in post(alice, message="Hi", request_id="r1")] == ["chunk", "chunk", "done"]
