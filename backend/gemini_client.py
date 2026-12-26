"""All communication with the Gemini API lives in this file."""

import logging
from collections.abc import Iterator

from google import genai

from backend.config import Config

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 60


class ChatError(Exception):
    """An error whose message is safe to show to the user."""


def _to_step(message: dict) -> dict:
    """Convert a {"role", "content"} message to the Interactions API format."""
    step_type = "user_input" if message["role"] == "user" else "model_output"
    return {"type": step_type, "content": [{"type": "text", "text": message["content"]}]}


def _explain(error: Exception) -> str:
    """Turn a technical error into a message the user can act on."""
    status = getattr(error, "status_code", None)
    detail = str(error).lower()

    if status == 429:
        return "Gemini quota exceeded or too many requests. Wait a moment, then try again."
    if status in (401, 403) or "api key" in detail or "api_key" in detail:
        return "The API key was rejected. Check GEMINI_API_KEY in the .env file."
    if status == 404:
        return "Model not found. Check GEMINI_MODEL in the .env file."
    if status is not None and status >= 500:
        return "Gemini's servers are having problems. Try again shortly."
    if status is not None:
        return f"Gemini rejected the request (code {status}). See the terminal for details."
    return "The request failed. Check your internet connection, then try again."


def stream_reply(config: Config, history: list[dict]) -> Iterator[str]:
    """Send the chat history and yield the reply chunk by chunk."""
    try:
        client = genai.Client(api_key=config.api_key)
        stream = client.interactions.create(
            model=config.model,
            input=[_to_step(message) for message in history],
            system_instruction=config.system_prompt,
            stream=True,
            store=False,  # do not store the conversation on Google's servers
        )

        received_text = False
        for event in stream:
            if event.event_type == "error":
                logger.error("Gemini returned an error: %s", event.error)
                raise ChatError("The reply was cut off by a Gemini error. Try again.")
            if event.event_type == "step.delta" and event.delta.type == "text":
                received_text = True
                yield event.delta.text

        if not received_text:
            raise ChatError("Gemini sent no reply. Try rephrasing your question.")
    except ChatError:
        raise
    except Exception as error:
        logger.exception("Request to Gemini failed")
        raise ChatError(_explain(error)) from error


def make_title(config: Config, question: str, answer: str) -> str:
    """Summarise a new chat in a few words. Falls back to the question itself."""
    fallback = " ".join(question.split())[:MAX_TITLE_LENGTH]
    try:
        client = genai.Client(api_key=config.api_key)
        interaction = client.interactions.create(
            model=config.model,
            input=f"Question: {question[:1000]}\nAnswer: {answer[:1000]}",
            system_instruction=(
                "Write a title of at most 5 words for this conversation, "
                "in the language of the question. Reply with the title only."
            ),
            store=False,
        )
        title = " ".join((interaction.output_text or "").split()).strip("\"'*#. ")
        return title[:MAX_TITLE_LENGTH] or fallback
    except Exception:
        logger.warning("Could not create a chat title", exc_info=True)
        return fallback
