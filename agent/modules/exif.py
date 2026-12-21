# agent/modules/exif.py
"""Read EXIF metadata from a local image or a bounded public image URL."""
import io
import os
import warnings
from fractions import Fraction
from pathlib import Path

from PIL import Image, ExifTags

from ._scope import request_public_http

IMAGE_TIMEOUT = 15
IMAGE_MAX_SIZE = 20 * 1024 * 1024  # 20 MB
IMAGE_MAX_PIXELS = 40_000_000
EXIF_ALLOWED_DIR = os.environ.get("GERYON_EXIF_ALLOWED_DIR", "").strip()


def module_exif(target: str) -> dict:
    result = {"target": target}

    target = target.strip()
    if not target:
        return {"error": "empty target"}

    is_url = target.lower().startswith(("http://", "https://"))
    result["source"] = "url" if is_url else "file"

    data = _download_image(target) if is_url else _read_local_image(target)
    if isinstance(data, dict) and data.get("error"):
        return {**result, **data}

    result["size_bytes"] = len(data)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(data))
            try:
                if img.width * img.height > IMAGE_MAX_PIXELS:
                    return {**result, "error": "image dimensions exceed the pixel limit"}
                img.load()
                result["format"] = img.format
                result["mode"] = img.mode
                result["dimensions"] = {"width": img.width, "height": img.height}
                exif = img.getexif()
                if not exif:
                    result["has_exif"] = False
                    result["raw"] = {}
                    return result

                result["has_exif"] = True
                raw = {}
                for tag_id, value in exif.items():
                    tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
                    if tag_name != "GPSInfo":
                        raw[tag_name] = _safe_value(value)
                result["raw"] = raw
                result["datetime"] = raw.get("DateTime") or raw.get("DateTimeOriginal")
                result["make"] = raw.get("Make")
                result["model"] = raw.get("Model")
                result["software"] = raw.get("Software")
                result["orientation"] = raw.get("Orientation")
                if result["make"] or result["model"]:
                    result["device"] = {
                        "make": result["make"],
                        "model": result["model"],
                    }

                gps = _extract_gps(exif)
                if gps:
                    result["has_gps"] = True
                    result["gps"] = gps
                else:
                    result["has_gps"] = False
                return result
            finally:
                img.close()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return {**result, "error": "image exceeds the safe pixel limit"}
    except Exception as exc:
        return {**result, "error": f"cannot read image metadata: {type(exc).__name__}"}


def _download_image(url: str) -> bytes | dict:
    try:
        response = request_public_http(
            url,
            method="GET",
            timeout=IMAGE_TIMEOUT,
            max_bytes=IMAGE_MAX_SIZE,
        )
        if response["too_large"]:
            return {"error": f"image too large (limit {IMAGE_MAX_SIZE} bytes)"}
        if response["status_code"] < 200 or response["status_code"] >= 300:
            return {
                "error": f"HTTP {response['status_code']} (redirects are not followed)"
            }
        if not response["body"]:
            return {"error": "empty image response"}
        return response["body"]
    except Exception as exc:
        return {"error": f"public image download failed: {type(exc).__name__}"}


def _read_local_image(path: str) -> bytes | dict:
    if not EXIF_ALLOWED_DIR:
        return {"error": "local image access is disabled; configure GERYON_EXIF_ALLOWED_DIR"}
    try:
        allowed_root = Path(EXIF_ALLOWED_DIR).expanduser().resolve()
        candidate = Path(path).expanduser().resolve(strict=True)
        if not candidate.is_relative_to(allowed_root):
            return {"error": "image path is outside GERYON_EXIF_ALLOWED_DIR"}
        if not candidate.is_file():
            return {"error": "image path is not a regular file"}
        size = candidate.stat().st_size
        if size > IMAGE_MAX_SIZE:
            return {"error": f"file too large ({size} bytes)"}
        with candidate.open("rb") as file_obj:
            data = file_obj.read(IMAGE_MAX_SIZE + 1)
        if len(data) > IMAGE_MAX_SIZE:
            return {"error": f"file too large (>{IMAGE_MAX_SIZE} bytes)"}
        return data
    except FileNotFoundError:
        return {"error": "file not found"}
    except Exception as exc:
        return {"error": f"file read failed: {type(exc).__name__}"}


def _extract_gps(exif) -> dict | None:
    try:
        gps_info = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:
        return None
    if not gps_info:
        return None

    def _to_deg(value):
        degrees, minutes, seconds = value
        degrees, minutes, seconds = float(degrees), float(minutes), float(seconds)
        if degrees < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
            raise ValueError("invalid GPS components")
        return degrees + minutes / 60 + seconds / 3600

    try:
        lat = _to_deg(gps_info[2])
        lon = _to_deg(gps_info[4])
        lat_ref = gps_info.get(1, "N")
        lon_ref = gps_info.get(3, "E")
        if lat_ref not in ("N", "S") or lon_ref not in ("E", "W"):
            return None
        if not (0 <= lat <= 90 and 0 <= lon <= 180):
            return None
        if lat_ref == "S":
            lat = -lat
        if lon_ref == "W":
            lon = -lon
        return {
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "altitude": _safe_value(gps_info.get(6)),
            "timestamp": _safe_value(gps_info.get(7)),
            "raw": {
                "lat_ref": lat_ref,
                "lon_ref": lon_ref,
                "lat": _safe_value(gps_info[2]),
                "lon": _safe_value(gps_info[4]),
            },
        }
    except Exception:
        return None


def _safe_value(value):
    """Convert EXIF values to JSON-serializable values."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, Fraction):
        return float(value)
    if isinstance(value, (tuple, list)):
        return [_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _safe_value(item) for key, item in value.items()}
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    try:
        return str(value)
    except Exception:
        return repr(value)
