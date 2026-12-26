"""All communication with the Gemini API lives in this file."""

import base64
import logging
from collections.abc import Iterator

from google import genai

from backend.config import Config

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 60


class ChatError(Exception):
    """An error whose message is safe to show to the user."""


# Old files are sent again with each question, up to this total size.
MAX_HISTORY_FILE_BYTES = 12 * 1024 * 1024


def _file_block(file: dict) -> dict:
    """Convert an attached file to an Interactions API content block."""
    if file["mime_type"] == "text/plain":
        text = file["data"].decode("utf-8")
        return {"type": "text", "text": f"File {file['name']}:\n{text}"}
    kind = "image" if file["mime_type"].startswith("image/") else "document"
    data = base64.b64encode(file["data"]).decode()
    return {"type": kind, "mime_type": file["mime_type"], "data": data}


def _to_steps(history: list[dict]) -> list[dict]:
    """Convert messages to Interactions API steps, keeping the newest files first."""
    budget = MAX_HISTORY_FILE_BYTES
    steps = []
    for index, message in enumerate(reversed(history)):
        content = []
        for file in message.get("files", []):
            # The files of the new question (index 0) are always included.
            if index == 0 or len(file["data"]) <= budget:
                content.append(_file_block(file))
                budget -= len(file["data"])
            else:
                content.append({"type": "text", "text": f"(File {file['name']} left out.)"})
        content.append({"type": "text", "text": message["content"]})
        step_type = "user_input" if message["role"] == "user" else "model_output"
        steps.append({"type": step_type, "content": content})
    return steps[::-1]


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


def stream_reply(config: Config, history: list[dict]) -> Iterator[str | dict]:
    """Send the chat history and yield the reply chunk by chunk.

    With web search, the last item is a dict: {"sources": [...], "suggestions": html}.
    """
    try:
        client = genai.Client(api_key=config.api_key)
        steps = _to_steps(history)
        if config.project_files:
            shared = [_file_block(file) for file in config.project_files]
            steps[0]["content"] = shared + steps[0]["content"]
        options = {"tools": [{"type": "google_search"}]} if config.web_search else {}
        stream = client.interactions.create(
            **options,
            model=config.model,
            input=steps,
            system_instruction=config.system_prompt,
            stream=True,
            store=False,  # do not store the conversation on Google's servers
        )

        received_text = False
        sources = {}  # url -> title, without duplicates
        suggestions = ""
        for event in stream:
            if event.event_type == "error":
                logger.error("Gemini returned an error: %s", event.error)
                raise ChatError("The reply was cut off by a Gemini error. Try again.")
            if event.event_type == "step.delta" and event.delta.type == "text":
                received_text = True
                yield event.delta.text
            elif event.event_type == "step.delta" and event.delta.type == "text_annotation_delta":
                for note in event.delta.annotations or []:
                    if note.type == "url_citation" and note.url:
                        sources[note.url] = note.title or note.url
            elif event.event_type == "step.delta" and event.delta.type == "google_search_result":
                for result in event.delta.result:
                    suggestions = result.search_suggestions or suggestions

        if not received_text:
            raise ChatError("Gemini sent no reply. Try rephrasing your question.")
        if sources or suggestions:
            yield {
                "sources": [{"url": url, "title": title} for url, title in sources.items()],
                "suggestions": suggestions,
            }
    except ChatError:
        raise
    except Exception as error:
        logger.exception("Request to Gemini failed")
        message = _explain(error)
        if config.web_search and getattr(error, "status_code", None) in (400, 403, 429):
            message = (
                "Gemini rejected the web search. It may not be included in your free tier, "
                "or the quota is used up. Turn off web search and try again."
            )
        raise ChatError(message) from error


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
