import pytest

from agent.modules import exif, http_check


def test_exif_local_files_disabled_without_explicit_root(monkeypatch, tmp_path):
    monkeypatch.delenv("GERYON_EXIF_LOCAL_ROOT", raising=False)

    result = exif._read_local_image(str(tmp_path / "photo.jpg"))

    assert result["error"].startswith("local file targets are disabled")


def test_exif_local_file_must_stay_inside_configured_root(monkeypatch, tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"not an image")
    monkeypatch.setenv("GERYON_EXIF_LOCAL_ROOT", str(allowed))

    result = exif._read_local_image(str(outside))

    assert result["error"] == "file is outside the configured EXIF import directory"


def test_exif_reads_relative_file_from_configured_root(monkeypatch, tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    image = allowed / "photo.jpg"
    image.write_bytes(b"sample-image-bytes")
    monkeypatch.setenv("GERYON_EXIF_LOCAL_ROOT", str(allowed))

    assert exif._read_local_image("photo.jpg") == b"sample-image-bytes"


def test_http_check_reports_redirect_without_following(monkeypatch):
    class Response:
        status_code = 302
        headers = {"location": "http://127.0.0.1/admin"}

    calls = []

    def fake_request(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(http_check, "request_public_http", fake_request)

    result = http_check.module_http_check({"url": "https://example.com/login"})

    assert result["http_code"] == 302
    assert result["redirect"] == "http://127.0.0.1/admin"
    assert len(calls) == 1
    assert calls[0][1]["max_bytes"] == 0


def test_http_check_rejects_non_public_url(monkeypatch):
    def reject(url, **kwargs):
        raise ValueError("invalid public HTTP target")

    monkeypatch.setattr(http_check, "request_public_http", reject)

    result = http_check.module_http_check({"url": "http://127.0.0.1/admin"})

    assert result["status"] == "unknown"
    assert "invalid public HTTP target" in result["error"]
