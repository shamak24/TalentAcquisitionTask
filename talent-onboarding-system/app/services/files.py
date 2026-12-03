"""Safe file uploads (resumes, onboarding documents)."""
from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import UploadFile

from app.config import settings

RESUME_EXTS = {".pdf", ".doc", ".docx"}
DOCUMENT_EXTS = {".pdf", ".png", ".jpg", ".jpeg"}

MIME_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class UploadError(ValueError):
    pass


async def save_upload(upload: UploadFile, subdir: str, allowed: set[str]) -> tuple[str, str]:
    """Validate and store an upload. Returns (path relative to UPLOAD_DIR, original filename)."""
    if not upload or not upload.filename:
        raise UploadError("Please choose a file to upload.")
    original = Path(upload.filename).name
    ext = Path(original).suffix.lower()
    if ext not in allowed:
        raise UploadError(f"Unsupported file type. Allowed: {', '.join(sorted(allowed))}")
    data = await upload.read()
    if not data:
        raise UploadError("The uploaded file is empty.")
    if len(data) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadError(f"File is too large (max {settings.MAX_UPLOAD_MB} MB).")
    # Basic magic-number check for PDFs / images so renamed executables are rejected.
    signatures = {".pdf": [b"%PDF"], ".png": [b"\x89PNG"], ".jpg": [b"\xff\xd8"], ".jpeg": [b"\xff\xd8"]}
    if ext in signatures and not any(data.startswith(sig) for sig in signatures[ext]):
        raise UploadError("The file content does not match its extension.")

    folder = settings.UPLOAD_DIR / subdir
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"{secrets.token_hex(12)}{ext}"
    stored.write_bytes(data)
    return str(stored.relative_to(settings.UPLOAD_DIR)), original


def resolve(rel_path: str) -> Path:
    """Resolve a stored relative path, refusing anything outside UPLOAD_DIR."""
    base = settings.UPLOAD_DIR.resolve()
    path = (base / rel_path).resolve()
    if base not in path.parents or not path.is_file():
        raise FileNotFoundError(rel_path)
    return path


def media_type(path: Path) -> str:
    return MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
