from PIL import Image

from agent.modules import exif


def test_remote_exif_rejects_private_url_before_connecting():
    result = exif._download_image("http://127.0.0.1/image.jpg")
    assert result["error"].startswith("public image download failed")


def test_local_exif_access_requires_explicit_directory(tmp_path, monkeypatch):
    image = tmp_path / "sample.jpg"
    Image.new("RGB", (4, 4)).save(image)

    monkeypatch.setattr(exif, "EXIF_ALLOWED_DIR", "")
    denied = exif._read_local_image(str(image))
    assert "disabled" in denied["error"]

    allowed_dir = tmp_path / "allowed"
    allowed_dir.mkdir()
    allowed_image = allowed_dir / "allowed.jpg"
    Image.new("RGB", (4, 4)).save(allowed_image)
    monkeypatch.setattr(exif, "EXIF_ALLOWED_DIR", str(allowed_dir))

    allowed = exif._read_local_image(str(allowed_image))
    assert isinstance(allowed, bytes)

    outside = exif._read_local_image(str(image))
    assert "outside" in outside["error"]
