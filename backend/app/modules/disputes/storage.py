"""Private Evidence Storage Abstraction (zero unrestricted public URLs).

Security invariants:
- Strictly allows JPG, JPEG, PNG, WebP, and PDF only.
- Verifies BOTH file extension AND magic bytes (content sniffing).
- Enforces configurable max file size (`DISPUTE_EVIDENCE_MAX_MB`, default 10 MB).
- Uses randomized UUID storage keys — never trusts user-supplied filenames or paths.
- Never silently persists production uploads onto ephemeral Render disk unless explicitly
  configured via `DISPUTE_EVIDENCE_STORAGE_BACKEND=local_private`.
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.core.exceptions import CollectIQError

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}

EXTENSION_TO_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(raw_name: str) -> str:
    base = Path(raw_name or "evidence").name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    return cleaned[:120] or "evidence"


def validate_evidence_file(filename: str, content: bytes) -> tuple[str, str, str]:
    """Validate extension, size, and magic bytes. Returns `(safe_name, mime_type, sha256)`."""
    settings = get_settings()
    max_bytes = max(1, settings.dispute_evidence_max_mb) * 1024 * 1024
    if not content:
        raise CollectIQError("Uploaded file is empty.", code="EMPTY_FILE", status_code=422)
    if len(content) > max_bytes:
        raise CollectIQError(
            f"File exceeds maximum allowed size of {settings.dispute_evidence_max_mb} MB.",
            code="FILE_TOO_LARGE",
            status_code=413,
        )

    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise CollectIQError(
            "Unsupported file type. Upload JPG, JPEG, PNG, WebP, or PDF.",
            code="UNSUPPORTED_FILE_TYPE",
            status_code=422,
        )

    # Strict magic-byte content validation
    valid_magic = False
    if ext in {".jpg", ".jpeg"}:
        valid_magic = content[:3] == b"\xff\xd8\xff"
    elif ext == ".png":
        valid_magic = content[:8] == b"\x89PNG\r\n\x1a\n"
    elif ext == ".webp":
        valid_magic = len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    elif ext == ".pdf":
        valid_magic = content[:5] == b"%PDF-"

    if not valid_magic:
        raise CollectIQError(
            "File content does not match the declared file type.",
            code="INVALID_FILE_CONTENT",
            status_code=422,
        )

    sha = hashlib.sha256(content).hexdigest()
    return safe_name, EXTENSION_TO_MIME[ext], sha


class EvidenceStorageBackend(Protocol):
    backend_name: str

    def is_configured(self) -> bool: ...

    def put_bytes(self, *, organization_id: uuid.UUID, extension: str, content: bytes) -> str: ...

    def get_bytes(self, *, organization_id: uuid.UUID, storage_key: str) -> bytes: ...


class LocalPrivateEvidenceStorage:
    """Private filesystem storage (for dev/test or explicitly mounted persistent volume)."""

    backend_name = "local_private"

    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir.resolve()

    def is_configured(self) -> bool:
        return True

    def _resolve_safe(self, storage_key: str) -> Path:
        # Enforce strict key pattern `<org_uuid>/<file_uuid>.<ext>` (prevents path traversal!)
        parts = storage_key.split("/")
        if len(parts) != 2 or any(".." in p or "\\" in p for p in parts):
            raise CollectIQError("Invalid storage reference.", status_code=400)
        target = (self._root / parts[0] / parts[1]).resolve()
        if not str(target).startswith(str(self._root) + os.sep):
            raise CollectIQError("Invalid storage path.", status_code=400)
        return target

    def put_bytes(self, *, organization_id: uuid.UUID, extension: str, content: bytes) -> str:
        ext = extension.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise CollectIQError("Unsupported file extension.", status_code=422)
        key = f"{organization_id}/{uuid.uuid4().hex}{ext}"
        target = self._resolve_safe(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return key

    def get_bytes(self, *, organization_id: uuid.UUID, storage_key: str) -> bytes:
        if not storage_key.startswith(f"{organization_id}/"):
            raise CollectIQError("Access denied to evidence file.", status_code=403)
        target = self._resolve_safe(storage_key)
        if not target.exists():
            raise CollectIQError(
                "Evidence file is not available in configured storage.",
                code="EVIDENCE_MISSING",
                status_code=404,
            )
        return target.read_bytes()


class UnconfiguredEvidenceStorage:
    backend_name = "unconfigured"

    def is_configured(self) -> bool:
        return False

    def put_bytes(self, *, organization_id: uuid.UUID, extension: str, content: bytes) -> str:
        raise CollectIQError(
            "Persistent evidence file storage is not configured in this environment. "
            "Configure DISPUTE_EVIDENCE_STORAGE_BACKEND=local_private with a persistent directory "
            "to enable uploads.",
            code="STORAGE_NOT_CONFIGURED",
            status_code=503,
        )

    def get_bytes(self, *, organization_id: uuid.UUID, storage_key: str) -> bytes:
        raise CollectIQError(
            "Evidence storage is not configured in this environment.",
            code="STORAGE_NOT_CONFIGURED",
            status_code=503,
        )


def get_evidence_storage() -> EvidenceStorageBackend:
    settings = get_settings()
    explicit_backend = (settings.dispute_evidence_storage_backend or "").strip().lower()
    if explicit_backend == "local_private":
        root = (
            Path(settings.dispute_evidence_local_dir)
            if settings.dispute_evidence_local_dir
            else Path(__file__).resolve().parents[4] / ".private_evidence"
        )
        return LocalPrivateEvidenceStorage(root)
    if explicit_backend == "unconfigured":
        return UnconfiguredEvidenceStorage()
    # Default: local_private in dev/test; honestly unconfigured in production (ephemeral Render FS)
    if settings.app_env in {"development", "test"}:
        root = (
            Path(settings.dispute_evidence_local_dir)
            if settings.dispute_evidence_local_dir
            else Path(__file__).resolve().parents[4] / ".private_evidence"
        )
        return LocalPrivateEvidenceStorage(root)
    return UnconfiguredEvidenceStorage()
