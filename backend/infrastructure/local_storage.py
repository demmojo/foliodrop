"""Disk-backed blob storage for running Folio on a laptop.

Enabled by setting ``LOCAL_BLOB_DIR``. Upload and download URLs point back at
the API itself (``/api/v1/local-blobs/...``), so the browser's direct-upload
flow works exactly as it does against signed GCS URLs, with no cloud account.
Never enabled in production (see ``backend.main.get_blob_storage``).
"""
import re
from pathlib import Path
from typing import List
from urllib.parse import quote

from backend.core.ports import IBlobStorage

_SAFE_SEGMENT = re.compile(r"[^a-zA-Z0-9_.-]")


def _sanitize_segment(segment: str) -> str:
    cleaned = _SAFE_SEGMENT.sub("", segment)
    if cleaned in {"", ".", ".."}:
        raise ValueError(f"Invalid blob path segment: {segment!r}")
    return cleaned


class LocalDiskBlobStorage(IBlobStorage):
    def __init__(self, root: str, public_base_url: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/")

    # -- helpers -----------------------------------------------------------
    def normalize(self, blob_path: str) -> str:
        """Return a safe, relative ``a/b/c`` path or raise ``ValueError``."""
        parts = [p for p in blob_path.replace("\\", "/").split("/") if p]
        if not parts:
            raise ValueError("Empty blob path")
        return "/".join(_sanitize_segment(p) for p in parts)

    def _file(self, blob_path: str) -> Path:
        target = (self.root / self.normalize(blob_path)).resolve()
        if self.root not in target.parents:
            raise ValueError("Blob path escapes storage root")
        return target

    def _url(self, blob_path: str) -> str:
        return f"{self.public_base_url}/api/v1/local-blobs/{quote(self.normalize(blob_path))}"

    def write(self, blob_path: str, data: bytes) -> str:
        target = self._file(blob_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return self.normalize(blob_path)

    def read(self, blob_path: str) -> bytes:
        return self._file(blob_path).read_bytes()

    # -- IBlobStorage ------------------------------------------------------
    def generate_upload_urls(self, session_id: str, files: List[str]) -> List[dict]:
        out = []
        for name in files:
            path = self.normalize(f"{session_id}/{name}")
            out.append({"file": name, "url": self._url(path), "path": path})
        return out

    def download_blobs(self, session_id: str, files: List[str]) -> List[bytes]:
        return [self.read(f"{session_id}/{name}") for name in files]

    def upload_blob(self, session_id: str, filename: str, data: bytes, content_type: str) -> str:
        return self.write(f"{session_id}/{filename}", data)

    def upload_blob_direct(self, blob_path: str, data: bytes, content_type: str) -> str:
        return self.write(blob_path, data)

    def generate_signed_url(self, blob_path: str, expiration_minutes: int = 15) -> str:
        return self._url(blob_path)

    def delete_blob(self, blob_path: str) -> None:
        target = self._file(blob_path)
        if target.exists():
            target.unlink()
