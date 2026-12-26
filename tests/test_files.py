"""File upload: validation, privacy, deletion, and what is sent to Gemini."""

import base64

import pytest

from backend.files import FileError, read_files
from backend.gemini_client import _to_steps
from tests.test_api import server, sign_up  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def encode(data):
    return base64.b64encode(data).decode()


@pytest.mark.parametrize(
    "name, data, mime_type",
    [("a.png", PNG, "image/png"), ("a.pdf", b"%PDF-1.7", "application/pdf"),
     ("notes.txt", b"hello", "text/plain")],
)
def test_supported_files(name, data, mime_type):
    assert read_files([(name, encode(data))])[0]["mime_type"] == mime_type


@pytest.mark.parametrize(
    "name, data",
    [("virus.exe", b"MZ\x00\x00"), ("fake.png", b"<script></script>"), ("empty.txt", b""),
     ("big.txt", b"a" * (5 * 1024 * 1024 + 1))],
)
def test_rejected_files(name, data):
    with pytest.raises(FileError):
        read_files([(name, encode(data))])


def test_folders_are_removed_from_names():
    assert read_files([("../../secret.txt", encode(b"x"))])[0]["name"] == "secret.txt"


def test_files_are_sent_to_gemini():
    files = read_files([("a.png", encode(PNG)), ("n.txt", encode(b"hello"))])
    content = _to_steps([{"role": "user", "content": "Look", "files": files}])[0]["content"]
    assert [block["type"] for block in content] == ["image", "text", "text"]
    assert content[0]["data"] == encode(PNG)


def test_upload_is_saved_private_and_deleted_with_chat(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    body = {"message": "", "files": [{"name": "a.png", "data": encode(PNG)}]}
    assert alice.post("/api/chat", json=body).status_code == 200
    chat_id = alice.get("/api/conversations").json()[0]["id"]
    question = alice.get(f"/api/conversations/{chat_id}/messages").json()[0]
    url = f"/api/attachments/{question['files'][0]['id']}"
    assert alice.get(url).content == PNG
    assert bob.get(url).status_code == 404
    alice.delete(f"/api/conversations/{chat_id}")
    assert alice.get(url).status_code == 404
