"""Load settings from the .env file and system_prompt.txt."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """A required setting is missing."""


@dataclass(frozen=True)
class Config:
    api_key: str
    model: str
    system_prompt: str
    project_files: tuple = ()  # files shared by every chat in a project
    web_search: bool = False


def load_google_keys() -> tuple[str, str] | None:
    """Google login is optional. None means it is not set up."""
    load_dotenv(ROOT_DIR / ".env", override=True)
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    return (client_id, secret) if client_id and secret else None


def web_search_enabled() -> bool:
    """Off unless .env says so: the Gemini free tier may not include it."""
    load_dotenv(ROOT_DIR / ".env", override=True)
    return os.getenv("ENABLE_WEB_SEARCH", "").strip().lower() in ("1", "true", "yes")


def load_config() -> Config:
    load_dotenv(ROOT_DIR / ".env", override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "").strip()

    if not api_key:
        raise ConfigError("GEMINI_API_KEY is missing from the .env file.")
    if not model:
        raise ConfigError("GEMINI_MODEL is missing from the .env file.")

    prompt_file = ROOT_DIR / "system_prompt.txt"
    if not prompt_file.exists():
        raise ConfigError("system_prompt.txt was not found.")

    return Config(api_key, model, prompt_file.read_text(encoding="utf-8").strip())
