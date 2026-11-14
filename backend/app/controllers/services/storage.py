"""File storage service: validated upload, storage and read-back of user files."""

from __future__ import annotations

import hashlib
import os
import uuid

from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.providers.storage import ALLOWED, MAGIC, _root
from app.models.models import (
    StoredFile,
)
from app.utils import NotFound, ValidationFailed


def save(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    s = get_settings()
    name = os.path.basename(filename or "upload")[:255]
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED:
        raise ValidationFailed(
            "This file type isn't allowed. Upload PDF, Office, text, image or ZIP files.", code="FILE_TYPE_NOT_ALLOWED"
        )
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"Files must be under {s.max_upload_mb} MB.", code="FILE_TOO_LARGE")
    if len(data) == 0:
        raise ValidationFailed("The file is empty.", code="FILE_EMPTY")
    magic = MAGIC.get(ext)
    if magic and not data.startswith(magic):
        raise ValidationFailed("The file content doesn't match its extension.", code="FILE_CONTENT_MISMATCH")
    key = uuid.uuid4().hex
    (_root() / key).write_bytes(data)
    f = StoredFile(
        owner_id=owner_id,
        purpose=purpose,
        original_name=name,
        content_type=ALLOWED[ext],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=key,
    )
    db.add(f)
    db.flush()
    return f


def read(f: StoredFile) -> bytes:
    path = (_root() / f.storage_key).resolve()
    if path.parent != _root().resolve() or not path.exists():
        raise NotFound("The file is no longer available.")
    return path.read_bytes()
