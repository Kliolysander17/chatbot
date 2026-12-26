"""Tests for the Gemini client. The real API is never called."""

from types import SimpleNamespace

import pytest

from backend import gemini_client
from backend.config import Config

CONFIG = Config(api_key="fake", model="fake-model", system_prompt="Be helpful.")
HISTORY = [{"role": "user", "content": "Hi"}]


def text_event(text):
    delta = SimpleNamespace(type="text", text=text)
    return SimpleNamespace(event_type="step.delta", delta=delta)


class ApiError(Exception):
    def __init__(self, status_code):
        super().__init__(f"error {status_code}")
        self.status_code = status_code


def use_fake_api(monkeypatch, create):
    client = SimpleNamespace(interactions=SimpleNamespace(create=create))
    monkeypatch.setattr(gemini_client.genai, "Client", lambda api_key: client)


def test_reply_arrives_in_chunks(monkeypatch):
    use_fake_api(monkeypatch, lambda **kwargs: [text_event("Hel"), text_event("lo")])
    assert list(gemini_client.stream_reply(CONFIG, HISTORY)) == ["Hel", "lo"]


@pytest.mark.parametrize(
    "status, expected",
    [(429, "quota"), (401, "API key"), (404, "Model not found"), (503, "server")],
)
def test_api_errors_become_clear_messages(monkeypatch, status, expected):
    def fail(**kwargs):
        raise ApiError(status)

    use_fake_api(monkeypatch, fail)
    with pytest.raises(gemini_client.ChatError, match=expected):
        list(gemini_client.stream_reply(CONFIG, HISTORY))


def test_empty_reply_is_an_error(monkeypatch):
    use_fake_api(monkeypatch, lambda **kwargs: [])
    with pytest.raises(gemini_client.ChatError, match="no reply"):
        list(gemini_client.stream_reply(CONFIG, HISTORY))
