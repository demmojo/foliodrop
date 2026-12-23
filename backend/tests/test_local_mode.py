"""Local demo mode (disk-backed blobs) and a few previously uncovered branches."""
import os
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.core.use_cases import ProcessHdrGroupUseCase
from backend.infrastructure.local_storage import LocalDiskBlobStorage
from backend.main import app, get_blob_storage
from backend.tests.test_use_cases_extra import _scene_circles_bytes, _scene_rectangles_bytes
from backend.tests.fakes import FakeBlobStorage, FakeDatabase, FakeEventPublisher, FakeTaskQueue

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_local_state():
    for attr in ("local_blobs", "db"):
        if hasattr(app.state, attr):
            delattr(app.state, attr)
    yield
    for attr in ("local_blobs", "db"):
        if hasattr(app.state, attr):
            delattr(app.state, attr)


# -- LocalDiskBlobStorage -----------------------------------------------------

def test_local_storage_round_trip(tmp_path):
    store = LocalDiskBlobStorage(str(tmp_path), "http://api.local/")
    [entry] = store.generate_upload_urls("sess", ["0001_IMG 1.jpg"])
    assert entry["path"] == "sess/0001_IMG1.jpg"
    assert entry["url"] == "http://api.local/api/v1/local-blobs/sess/0001_IMG1.jpg"

    store.write(entry["path"], b"abc")
    assert store.download_blobs("sess", ["0001_IMG 1.jpg"]) == [b"abc"]
    assert store.upload_blob("sess", "out.jpg", b"x", "image/jpeg") == "sess/out.jpg"
    assert store.upload_blob_direct("a/b/c.jpg", b"y", "image/jpeg") == "a/b/c.jpg"
    assert store.generate_signed_url("a/b/c.jpg").endswith("/api/v1/local-blobs/a/b/c.jpg")

    store.delete_blob("a/b/c.jpg")
    store.delete_blob("a/b/c.jpg")  # deleting twice is a no-op
    assert not (tmp_path / "a" / "b" / "c.jpg").exists()


@pytest.mark.parametrize("bad", ["", "/", "../etc/passwd", "a/../../b", "sess/.."])
def test_local_storage_rejects_traversal(tmp_path, bad):
    store = LocalDiskBlobStorage(str(tmp_path), "http://api.local")
    with pytest.raises(ValueError):
        store.write(bad, b"x")


def test_local_storage_rejects_symlink_escape(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside)
    store = LocalDiskBlobStorage(str(root), "http://api.local")
    with pytest.raises(ValueError):
        store.write("link/x.jpg", b"x")


# -- API wiring ----------------------------------------------------------------

def test_local_blob_routes_disabled_by_default():
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("LOCAL_BLOB_DIR", None)
        assert client.put("/api/v1/local-blobs/s/a.jpg", content=b"x").status_code == 404
        assert client.get("/api/v1/local-blobs/s/a.jpg").status_code == 404
        assert isinstance(get_blob_storage(), FakeBlobStorage)


def test_local_blob_routes_disabled_in_production(tmp_path):
    env = {"LOCAL_BLOB_DIR": str(tmp_path), "APP_ENV": "production"}
    with patch.dict(os.environ, env):
        assert client.get("/api/v1/local-blobs/s/a.jpg").status_code == 404


def test_local_blob_upload_and_download(tmp_path):
    with patch.dict(os.environ, {"LOCAL_BLOB_DIR": str(tmp_path)}):
        storage = get_blob_storage()
        assert isinstance(storage, LocalDiskBlobStorage)
        assert get_blob_storage() is storage  # reused while the root is unchanged

        res = client.put("/api/v1/local-blobs/sess/a.jpg", content=b"jpeg-bytes")
        assert res.status_code == 200
        assert res.json() == {"path": "sess/a.jpg"}

        res = client.get("/api/v1/local-blobs/sess/a.jpg")
        assert res.status_code == 200
        assert res.content == b"jpeg-bytes"
        assert res.headers["content-type"] == "image/jpeg"

        (tmp_path / "sess" / "blob").write_bytes(b"?")
        assert client.get("/api/v1/local-blobs/sess/blob").headers["content-type"] == "application/octet-stream"
        assert client.get("/api/v1/local-blobs/sess/missing.jpg").status_code == 404
        assert client.get("/api/v1/local-blobs/sess/..").status_code == 404
        assert client.put("/api/v1/local-blobs/sess/..", content=b"x").status_code == 400


def test_local_blob_upload_size_limit(tmp_path):
    with patch.dict(os.environ, {"LOCAL_BLOB_DIR": str(tmp_path)}), patch("backend.main.MAX_UPLOAD_BYTES", 3):
        assert client.put("/api/v1/local-blobs/sess/a.jpg", content=b"too-big").status_code == 413


def test_local_storage_recreated_when_root_changes(tmp_path):
    with patch.dict(os.environ, {"LOCAL_BLOB_DIR": str(tmp_path / "one")}):
        first = get_blob_storage()
    with patch.dict(os.environ, {"LOCAL_BLOB_DIR": str(tmp_path / "two")}):
        assert get_blob_storage() is not first


# -- previously uncovered branches ---------------------------------------------

def test_init_firebase_passes_explicit_project_id():
    from backend.core.auth import _init_firebase
    with patch("backend.core.auth.firebase_admin") as mock_admin, patch.dict(os.environ, {"FIREBASE_PROJECT_ID": "demo-folio"}):
        mock_admin._apps = {}
        _init_firebase()
        mock_admin.initialize_app.assert_called_once_with(options={"projectId": "demo-folio"})


def _bracket(value: int) -> bytes:
    """A feature-rich synthetic room at a given exposure offset (same scene for any value)."""
    img = cv2.imdecode(np.frombuffer(_scene_rectangles_bytes(seed=5), np.uint8), cv2.IMREAD_COLOR)
    shifted = np.clip(img.astype(np.int16) + (value - 110), 0, 255).astype(np.uint8)
    return cv2.imencode(".jpg", shifted)[1].tobytes()


def _use_case(download):
    storage = FakeBlobStorage()
    storage.download_blobs = download
    db = FakeDatabase()
    return ProcessHdrGroupUseCase(FakeEventPublisher(), FakeTaskQueue(), storage, db), db


@pytest.mark.asyncio
async def test_cache_miss_stores_result_when_enabled():
    brackets = [_bracket(80), _bracket(140)]
    use_case, db = _use_case(lambda s, f: brackets)
    db.save_job("job", "sess", "PENDING", "k")
    with patch.dict(os.environ, {"ENABLE_GROUP_CACHE": "1"}):
        out = await use_case.execute("ag", "job", "sess", "Kitchen", ["a.jpg", "b.jpg"])
    assert out["status"] == "COMPLETED"
    assert db.group_cache  # result cached for the next identical bracket set


@pytest.mark.asyncio
async def test_thumbnail_falls_back_to_jpeg_when_webp_unavailable():
    brackets = [_bracket(80), _bracket(140)]
    use_case, db = _use_case(lambda s, f: brackets)
    real_imencode = cv2.imencode

    def no_webp(ext, *args, **kwargs):
        if ext == ".webp":
            return False, None
        return real_imencode(ext, *args, **kwargs)

    with patch("cv2.imencode", side_effect=no_webp):
        out = await use_case.execute("ag", "job", "sess", "Kitchen", ["a.jpg", "b.jpg"])
    assert out["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_thumbnail_encoding_failure_is_reported():
    brackets = [_bracket(80), _bracket(140)]
    use_case, db = _use_case(lambda s, f: brackets)
    real_imencode = cv2.imencode

    def no_thumbs(ext, img, *args, **kwargs):
        if ext in {".webp"} or (ext == ".jpg" and max(img.shape[:2]) == 800):
            return False, None
        return real_imencode(ext, img, *args, **kwargs)

    with patch("cv2.imencode", side_effect=no_thumbs):
        out = await use_case.execute("ag", "job", "sess", "Kitchen", ["a.jpg", "b.jpg"])
    assert out["status"] == "error"


@pytest.mark.parametrize("jpeg_works, expected", [(True, "FLAGGED"), (False, "error")])
@pytest.mark.asyncio
async def test_flagged_fallback_thumbnail_encoding(jpeg_works, expected):
    brackets = [_scene_rectangles_bytes(seed=1), _scene_circles_bytes(seed=99)]
    use_case, db = _use_case(lambda s, f: brackets)
    real_imencode = cv2.imencode

    def patched(ext, img, *args, **kwargs):
        is_thumb = max(img.shape[:2]) == 800
        if is_thumb and (ext == ".webp" or not jpeg_works):
            return False, None
        return real_imencode(ext, img, *args, **kwargs)

    with patch("cv2.imencode", side_effect=patched):
        out = await use_case.execute("ag", "job", "sess", "Kitchen", ["a.jpg", "b.jpg"])
    assert out["status"] == expected


@pytest.mark.parametrize("path, body", [
    ("/api/v1/upload-urls", {"session_id": "s", "files": ["a.jpg"]}),
    ("/api/v1/group-photos", {"files": []}),
])
def test_costly_routes_require_sign_in_in_production(path, body):
    with patch.dict(os.environ, {"APP_ENV": "production"}):
        assert client.post(path, json=body).status_code == 401
