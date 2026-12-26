"""Projects: ownership, moving chats, instructions, and database upgrade."""

import sqlite3

from backend import app as app_module
from backend.database import Database
from tests.test_api import send, server, sign_up  # noqa: F401


def make_project(client, name="School", instructions="Use simple words."):
    return client.post("/api/projects", json={"name": name, "instructions": instructions}).json()


def test_instructions_reach_gemini(server, monkeypatch):  # noqa: F811
    prompts = []

    def fake_reply(config, history):
        prompts.append(config.system_prompt)
        yield "ok"

    monkeypatch.setattr(app_module, "stream_reply", fake_reply)
    client = sign_up(server, "alice")
    project = make_project(client)
    response = client.post("/api/chat", json={"message": "Hi", "project_id": project["id"]})
    assert response.status_code == 200
    chat = client.get("/api/conversations").json()[0]
    assert chat["project_id"] == project["id"]
    send(client, "Again", chat["id"])
    assert all("Use simple words." in prompt for prompt in prompts)


def test_move_chat_and_delete_project(server):  # noqa: F811
    client = sign_up(server, "alice")
    chat_id = send(client, "Hi")[-1]["conversation_id"]
    project = make_project(client)
    url = f"/api/conversations/{chat_id}"
    assert client.patch(url, json={"project_id": project["id"]}).json()["project_id"] == project["id"]
    assert client.patch(url, json={"title": "Kept"}).json()["project_id"] == project["id"]
    assert client.patch(url, json={"project_id": None}).json()["project_id"] is None
    client.patch(url, json={"project_id": project["id"]})
    client.delete(f"/api/projects/{project['id']}")
    assert client.get("/api/conversations").json() == [
        {"id": chat_id, "title": "Kept", "project_id": None}
    ]


def test_projects_are_private(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    project_id = make_project(alice)["id"]
    bob_chat = send(bob, "Hi")[-1]["conversation_id"]
    url = f"/api/projects/{project_id}"
    assert bob.get("/api/projects").json() == []
    assert bob.patch(url, json={"name": "x"}).status_code == 404
    assert bob.delete(url).status_code == 404
    moved = bob.patch(f"/api/conversations/{bob_chat}", json={"project_id": project_id})
    assert moved.status_code == 404
    started = bob.post("/api/chat", json={"message": "x", "project_id": project_id})
    assert started.status_code == 404


def test_old_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE conversations (id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT);"
        "INSERT INTO conversations VALUES (1, 1, 'Old chat');"
    )
    conn.commit()
    conn.close()
    assert Database(path).list_conversations(1) == [
        {"id": 1, "title": "Old chat", "project_id": None}
    ]
