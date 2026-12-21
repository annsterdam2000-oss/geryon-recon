# agent/modules/exif.py
import io
import os
import tempfile
from pathlib import Path
from fractions import Fraction
from PIL import Image, ExifTags

from ._scope import request_public_http


IMAGE_TIMEOUT = 15
IMAGE_MAX_SIZE = 20 * 1024 * 1024  # 20 MB
IMAGE_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " \
                   "AppleWebKit/537.36 (KHTML, like Gecko) " \
                   "Chrome/120.0 Safari/537.36"


def module_exif(target: str) -> dict:
    result = {"target": target}

    target = target.strip()
    if not target:
        return {"error": "empty target"}

    # --- получаем байты изображения ---
    is_url = target.lower().startswith(("http://", "https://"))
    result["source"] = "url" if is_url else "file"

    if is_url:
        data = _download_image(target)
    else:
        data = _read_local_image(target)

    if isinstance(data, dict) and data.get("error"):
        return {**result, **data}

    result["size_bytes"] = len(data)

    # --- открываем через Pillow ---
    try:
        img = Image.open(io.BytesIO(data))
        if img.width <= 0 or img.height <= 0 or img.width * img.height > 40_000_000:
            return {**result, "error": "image dimensions exceed the processing limit"}
        img.load()  # форсируем загрузку
    except Exception as e:
        return {**result, "error": f"cannot open image: {e}"}

    result["format"] = img.format
    result["mode"] = img.mode
    result["dimensions"] = {"width": img.width, "height": img.height}

    # --- EXIF ---
    try:
        exif = img.getexif()
    except Exception as e:
        return {**result, "error": f"cannot read exif: {e}"}

    if not exif:
        result["has_exif"] = False
        result["raw"] = {}
        return result

    result["has_exif"] = True

    # --- разбор тегов ---
    raw = {}
    for tag_id, value in exif.items():
        tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
        # GPSInfo — отдельный вложенный блок
        if tag_name == "GPSInfo":
            continue
        raw[tag_name] = _safe_value(value)
    result["raw"] = raw

    # --- основные поля ---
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

    # --- GPS ---
    gps = _extract_gps(exif)
    if gps:
        result["has_gps"] = True
        result["gps"] = gps
    else:
        result["has_gps"] = False

    return result


# ---------- получение файла ----------

def _download_image(url: str) -> bytes | dict:
    try:
        response = request_public_http(
            url,
            timeout=IMAGE_TIMEOUT,
            max_bytes=IMAGE_MAX_SIZE,
            headers={"Accept": "image/*"},
        )
        if response.status_code >= 400:
            return {"error": f"HTTP {response.status_code}"}
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type and not content_type.startswith("image/"):
            return {"error": "URL did not return an image content type"}
        if not response.content:
            return {"error": "empty image response"}
        return response.content
    except TimeoutError:
        return {"error": "timeout"}
    except Exception as exc:
        return {"error": str(exc)}


def _read_local_image(path: str) -> bytes | dict:
    """Read only from an explicitly configured local EXIF import directory."""
    allowed_root = os.getenv("GERYON_EXIF_LOCAL_ROOT")
    if not allowed_root:
        return {"error": "local file targets are disabled; configure GERYON_EXIF_LOCAL_ROOT"}
    try:
        root = Path(allowed_root).expanduser().resolve(strict=True)
        requested = Path(path).expanduser()
        candidate = requested.resolve(strict=True) if requested.is_absolute() else (root / requested).resolve(strict=True)
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return {"error": "file is outside the configured EXIF import directory"}
        size = candidate.stat().st_size
        if size > IMAGE_MAX_SIZE:
            return {"error": f"file too large ({size} bytes)"}
        return candidate.read_bytes()
    except FileNotFoundError:
        return {"error": "file not found"}
    except Exception as exc:
        return {"error": str(exc)}


# ---------- GPS ----------

def _extract_gps(exif) -> dict | None:
    try:
        gps_info = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:
        return None
    if not gps_info:
        return None

    def _to_deg(value):
        d, m, s = value
        return float(d) + float(m) / 60 + float(s) / 3600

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


# ---------- утилиты ----------

def _safe_value(v):
    """Приводит EXIF-значение к JSON-сериализуемому виду."""
    if isinstance(v, bytes):
        try:
            return v.decode("utf-8", errors="replace")
        except Exception:
            return repr(v)
    if isinstance(v, Fraction):
        return float(v)
    if isinstance(v, (tuple, list)):
        return [_safe_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _safe_value(val) for k, val in v.items()}
    if isinstance(v, (int, float, str, bool)) or v is None:
        return v
    try:
        return str(v)
    except Exception:
        return repr(v)