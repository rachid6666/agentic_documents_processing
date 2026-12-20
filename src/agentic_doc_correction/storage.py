"""Content-addressed local storage with immutable object writes."""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
from pathlib import Path, PurePosixPath
from typing import Protocol
from zipfile import ZipFile


class ArtifactStore(Protocol):
    def put(self, content: bytes) -> str: ...
    def read(self, key: str) -> bytes: ...


class LocalArtifactStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError("artifact path leaves the storage root")
        return path

    def put(self, content: bytes) -> str:
        digest = hashlib.sha256(content).hexdigest()
        key = f"objects/{digest[:2]}/{digest}"
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
                temporary = Path(target.name)
                target.write(content)
                target.flush()
                os.fsync(target.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != content:
                    raise ValueError("immutable artifact content mismatch") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return key

    def read(self, key: str) -> bytes:
        return self.path(key).read_bytes()


def safe_asset_name(name: str) -> str:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts or ":" in normalized or not path.name:
        raise ValueError("asset path must be a portable relative path")
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise ValueError("only raster image assets are supported")
    return path.as_posix()


def unpack_assets(content: bytes, *, max_bytes: int, max_count: int) -> dict[str, bytes]:
    assets: dict[str, bytes] = {}
    with ZipFile(io.BytesIO(content)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if len(entries) > max_count or sum(entry.file_size for entry in entries) > max_bytes:
            raise ValueError("asset archive exceeds the configured limits")
        for entry in entries:
            name = safe_asset_name(entry.filename)
            if name in assets or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("duplicate asset names and archive symlinks are unsupported")
            assets[name] = archive.read(entry)
    return assets
