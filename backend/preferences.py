"""Turn a user's ratings into guidance for later answers.

This does not train the model. It adds a few notes to the system prompt.
"""

from backend.database import Database


def personal_guidance(settings) -> str:
    """Turn the user's settings into instructions for the system prompt."""
    lines = []
    if settings.nickname.strip():
        lines.append(f"The user likes to be called {settings.nickname.strip()}.")
    lines.append({
        "default": "",
        "short": "Keep answers short unless asked for more.",
        "detailed": "Give detailed answers with explanations and examples.",
    }[settings.length])
    lines.append({
        "default": "",
        "casual": "Use a relaxed, friendly, casual tone.",
        "formal": "Use a formal, polite tone.",
    }[settings.tone])
    lines.append({
        "auto": "",
        "en": "Always answer in English.",
        "id": "Always answer in Indonesian.",
    }[settings.language])
    if settings.instructions.strip():
        lines.append(f"The user's own instructions:\n{settings.instructions.strip()}")
    return "\n".join(line for line in lines if line)


def _excerpt(text: str) -> str:
    return " ".join(text.split())[:300]


def feedback_guidance(db: Database, user_id: int) -> str:
    liked = [f"- {_excerpt(item['content'])}" for item in db.get_rated_answers(user_id, 1)]
    disliked = []
    for item in db.get_rated_answers(user_id, -1):
        if item["note"]:
            disliked.append(f"- Complaint: {_excerpt(item['note'])}")
        else:
            disliked.append(f"- {_excerpt(item['content'])}")
    if not liked and not disliked:
        return ""

    parts = ["This user rated earlier answers. Use this only to adjust style and detail."]
    if liked:
        parts.append("Answers the user liked:\n" + "\n".join(liked))
    if disliked:
        parts.append("Avoid what the user disliked:\n" + "\n".join(disliked))
    return "\n\n".join(parts)
