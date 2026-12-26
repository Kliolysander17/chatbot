import base64

from backend import app as app_module
from tests.test_api import server, sign_up  # noqa: F401
from tests.test_projects import make_project

NOTES = {"name": "notes.md", "data": base64.b64encode(b"# Exam on Friday").decode()}


def test_project_file_reaches_gemini_and_can_be_removed(server, monkeypatch):  # noqa: F811
    seen = []

    def fake_reply(config, history):
        seen.append([file["name"] for file in config.project_files])
        yield "ok"

    monkeypatch.setattr(app_module, "stream_reply", fake_reply)
    client = sign_up(server, "alice")
    project_id = make_project(client)["id"]
    url = f"/api/projects/{project_id}/files"
    file_id = client.post(url, json=NOTES).json()[0]["id"]
    client.post("/api/chat", json={"message": "When?", "project_id": project_id})
    client.delete(f"{url}/{file_id}")
    client.post("/api/chat", json={"message": "Again", "project_id": project_id})
    assert seen == [["notes.md"], []]


def test_project_files_are_private_and_limited(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    url = f"/api/projects/{make_project(alice)['id']}/files"
    file_id = alice.post(url, json=NOTES).json()[0]["id"]
    assert bob.post(url, json=NOTES).status_code == 404
    assert bob.delete(f"{url}/{file_id}").status_code == 404
    for _ in range(4):
        assert alice.post(url, json=NOTES).status_code == 200
    assert alice.post(url, json=NOTES).status_code == 400
