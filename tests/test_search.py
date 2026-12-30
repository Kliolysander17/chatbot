"""Web search: the request, the sources, error message, and privacy."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from backend import app as app_module
from backend import gemini_client
from tests.test_api import server, sign_up  # noqa: F401
from tests.test_gemini_client import CONFIG, HISTORY, ApiError, text_event, use_fake_api

SEARCH = replace(CONFIG, web_search=True)
WEB = {"sources": [{"url": "https://example.com", "title": "Example"}], "suggestions": "<b>s</b>"}


def delta(**fields):
    return SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(**fields))


def test_search_tool_and_sources(monkeypatch):
    sent = {}
    note = SimpleNamespace(type="url_citation", url="https://example.com", title="Example")
    result = SimpleNamespace(search_suggestions="<b>s</b>")

    def create(**kwargs):
        sent.update(kwargs)
        return [
            delta(type="google_search_result", result=[result]),
            text_event("Answer"),
            delta(type="text_annotation_delta", annotations=[note, note]),
        ]

    use_fake_api(monkeypatch, create)
    assert list(gemini_client.stream_reply(SEARCH, HISTORY)) == ["Answer", WEB]
    assert sent["tools"] == [{"type": "google_search"}]


def test_rejected_search_is_explained(monkeypatch):
    def fail(**kwargs):
        raise ApiError(429)

    use_fake_api(monkeypatch, fail)
    with pytest.raises(gemini_client.ChatError, match="Turn off web search"):
        list(gemini_client.stream_reply(SEARCH, HISTORY))


def test_sources_are_saved_and_private(server, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setattr(app_module, "stream_reply", lambda config, history: iter(["Hi", WEB]))
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    alice.post("/api/chat", json={"message": "News?", "web_search": True})
    chat_id = alice.get("/api/conversations").json()[0]["id"]
    answer = alice.get(f"/api/conversations/{chat_id}/messages").json()[1]
    assert answer["sources"] == WEB["sources"]
    url = f"/api/messages/{answer['id']}/suggestions"
    response = alice.get(url)
    assert "<b>s</b>" in response.text
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert bob.get(url).status_code == 404
