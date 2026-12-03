"""Blob storage for uploaded files. Local filesystem today; the interface fits S3 later."""

from __future__ import annotations

import asyncio
import hashlib
import os
import uuid
from pathlib import Path
from typing import BinaryIO, Protocol

from ancora.config import get_settings


class Storage(Protocol):
    async def save(self, stream: BinaryIO, *, suffix: str, max_bytes: int) -> tuple[str, int, str]:
        """Store a stream. Returns (key, size_bytes, sha256)."""

    async def read(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...


class FileTooLargeError(Exception):
    pass


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("invalid storage key")
        return path

    async def save(self, stream: BinaryIO, *, suffix: str, max_bytes: int) -> tuple[str, int, str]:
        return await asyncio.to_thread(self._save_sync, stream, suffix, max_bytes)

    def _save_sync(self, stream: BinaryIO, suffix: str, max_bytes: int) -> tuple[str, int, str]:
        file_id = uuid.uuid4().hex
        key = f"{file_id[:2]}/{file_id}{suffix.lower()}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            with tmp.open("wb") as out:
                while block := stream.read(1024 * 1024):
                    size += len(block)
                    if size > max_bytes:
                        raise FileTooLargeError
                    digest.update(block)
                    out.write(block)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return key, size, digest.hexdigest()

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(get_settings().storage_dir)
    return _storage
