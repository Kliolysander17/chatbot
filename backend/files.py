"""Checks uploaded files. The type is read from the content, not trusted from the browser."""

import base64
import binascii
from pathlib import PurePosixPath

MAX_FILES = 3
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_PROJECT_FILES = 5
MAX_PROJECT_BYTES = 10 * 1024 * 1024
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".css", ".sql"}


class FileError(Exception):
    """Error whose message is safe to show to users."""


def _detect_type(name: str, data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if PurePosixPath(name.lower()).suffix in TEXT_EXTENSIONS and b"\x00" not in data:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return "text/plain"
    return None


def read_files(uploads: list[tuple[str, str]]) -> list[dict]:
    """Turn (name, base64) pairs into checked {"name", "mime_type", "data"} dicts."""
    if len(uploads) > MAX_FILES:
        raise FileError(f"Attach at most {MAX_FILES} files at a time.")
    files = []
    for name, encoded in uploads:
        # Keep only the file name, without folders or control characters.
        name = "".join(c for c in name.replace("\\", "/").split("/")[-1] if c.isprintable())
        name = name[:100] or "file"
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as error:
            raise FileError(f"{name} could not be read.") from error
        if not data:
            raise FileError(f"{name} is empty.")
        if len(data) > MAX_FILE_BYTES:
            raise FileError(f"{name} is larger than 5 MB.")
        mime_type = _detect_type(name, data)
        if mime_type is None:
            raise FileError(f"{name} is not supported. Use an image, PDF, or text file.")
        files.append({"name": name, "mime_type": mime_type, "data": data})
    return files
