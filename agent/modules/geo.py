# agent/modules/geo.py
"""Address and coordinate lookup through public OpenStreetMap services."""
import json
import math
import os
import re
import threading
import time

import requests


NOMINATIM_URL = "https://nominatim.openstreetmap.org"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
CONTACT_EMAIL = os.environ.get("GERYON_CONTACT_EMAIL", "").strip()
NOMINATIM_USER_AGENT = (
    f"Geryon-Recon/2.0 ({CONTACT_EMAIL})"
    if CONTACT_EMAIL else "Geryon-Recon/2.0"
)

GEO_TIMEOUT = 15
MAX_GEO_RESPONSE_BYTES = 2 * 1024 * 1024
NEARBY_RADIUS_M = 100
NEARBY_MAX = 30
NEARBY_CATEGORIES = {
    "amenity": [
        "cafe", "restaurant", "fast_food", "bar", "pub",
        "bank", "atm", "pharmacy", "hospital", "clinic",
        "school", "university", "kindergarten",
        "police", "fire_station", "post_office",
        "fuel", "parking", "bus_station",
    ],
    "shop": ["supermarket", "convenience", "bakery"],
    "public_transport": ["station", "stop_position", "platform"],
    "railway": ["station", "subway_entrance", "tram_stop"],
}

COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


_RATE_LOCK = threading.Lock()
_LAST_REQUEST_AT = {"nominatim": 0.0, "overpass": 0.0}


def _wait_for_rate_slot(service: str, interval_seconds: float) -> None:
    """Space requests to public OSM services within this agent process."""
    if service not in _LAST_REQUEST_AT or interval_seconds < 0:
        raise ValueError("invalid rate-limit service or interval")
    with _RATE_LOCK:
        elapsed = time.monotonic() - _LAST_REQUEST_AT[service]
        delay = interval_seconds - elapsed
        if delay > 0:
            time.sleep(delay)
        _LAST_REQUEST_AT[service] = time.monotonic()


def _bounded_json(response):
    chunks = []
    size = 0
    try:
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_GEO_RESPONSE_BYTES:
                raise ValueError("geo response exceeds the 2 MB limit")
            chunks.append(chunk)
        return json.loads(b"".join(chunks))
    finally:
        response.close()


def module_geo(target: str) -> dict:
    result = {"target": target}
    target = target.strip()
    if not target:
        return {"error": "empty target"}
    if len(target) > 512:
        return {"error": "address must not exceed 512 characters"}

    match = COORD_RE.fullmatch(target)
    if match:
        lat, lon = float(match.group(1)), float(match.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return {"error": "invalid coordinates range"}
        result["input_type"] = "coords"
        result["lat"] = lat
        result["lon"] = lon
        result["address"] = _reverse_geocode(lat, lon)
    else:
        result["input_type"] = "address"
        geo = _forward_geocode(target)
        if geo.get("error"):
            return {**result, "error": geo["error"]}
        result["lat"] = geo["lat"]
        result["lon"] = geo["lon"]
        result["address"] = geo["address"]
        result["display_name"] = geo.get("display_name")
        result["type"] = geo.get("type")

    if result.get("lat") is not None and result.get("lon") is not None:
        result["nearby"] = _nearby(result["lat"], result["lon"])
    return result


def _nominatim_get(path: str, params: dict) -> dict:
    try:
        _wait_for_rate_slot("nominatim", 1.0)
        response = requests.get(
            f"{NOMINATIM_URL}{path}",
            params=params,
            headers={"User-Agent": NOMINATIM_USER_AGENT},
            timeout=GEO_TIMEOUT,
            stream=True,
            allow_redirects=False,
        )
        if response.status_code == 429:
            response.close()
            return {"error": "nominatim rate limit (429)"}
        if response.status_code >= 300:
            status = response.status_code
            response.close()
            return {"error": f"nominatim HTTP {status}"}
        data = _bounded_json(response)
        return data if isinstance(data, (dict, list)) else {"error": "invalid Nominatim response"}
    except requests.exceptions.Timeout:
        return {"error": "nominatim timeout"}
    except Exception as exc:
        return {"error": f"nominatim request failed: {type(exc).__name__}"}


def _reverse_geocode(lat: float, lon: float) -> dict:
    data = _nominatim_get("/reverse", {
        "lat": lat, "lon": lon, "format": "json", "zoom": 18,
        "addressdetails": 1, "accept-language": "ru,en",
    })
    if not data or "error" in data:
        return {"error": data.get("error", "not found")}

    address = data.get("address", {})
    return {
        "country": address.get("country"),
        "country_code": address.get("country_code"),
        "region": address.get("state") or address.get("region"),
        "city": address.get("city") or address.get("town") or address.get("village") or address.get("municipality"),
        "suburb": address.get("suburb") or address.get("neighbourhood") or address.get("city_district"),
        "road": address.get("road"),
        "house_number": address.get("house_number"),
        "postcode": address.get("postcode"),
        "display_name": data.get("display_name"),
        "type": data.get("type"),
    }


def _forward_geocode(query: str) -> dict:
    data = _nominatim_get("/search", {
        "q": query, "format": "json", "limit": 1,
        "addressdetails": 1, "accept-language": "ru,en",
    })
    if isinstance(data, dict) and "error" in data:
        return data
    if not data or not isinstance(data, list):
        return {"error": "address not found"}

    first = data[0]
    try:
        lat = float(first["lat"])
        lon = float(first["lon"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return {"error": "Nominatim returned invalid coordinates"}
    except (KeyError, TypeError, ValueError):
        return {"error": "Nominatim returned invalid coordinates"}

    address = first.get("address", {})
    return {
        "lat": lat,
        "lon": lon,
        "display_name": first.get("display_name"),
        "type": first.get("type"),
        "address": {
            "country": address.get("country"),
            "country_code": address.get("country_code"),
            "region": address.get("state") or address.get("region"),
            "city": address.get("city") or address.get("town") or address.get("village") or address.get("municipality"),
            "suburb": address.get("suburb") or address.get("neighbourhood") or address.get("city_district"),
            "road": address.get("road"),
            "house_number": address.get("house_number"),
            "postcode": address.get("postcode"),
        },
    }


def _nearby(lat: float, lon: float) -> list:
    filters = []
    for key, values in NEARBY_CATEGORIES.items():
        for value in values:
            filters.append(f'node["{key}"="{value}"](around:{NEARBY_RADIUS_M},{lat},{lon});')
            filters.append(f'way["{key}"="{value}"](around:{NEARBY_RADIUS_M},{lat},{lon});')

    query = f"""
    [out:json][timeout:15];
    (
      {''.join(filters)}
    );
    out center {NEARBY_MAX};
    """
    headers = {
        "User-Agent": NOMINATIM_USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }

    try:
        _wait_for_rate_slot("overpass", 5.0)
        response = requests.post(
            OVERPASS_URL,
            data={"data": query},
            headers=headers,
            timeout=GEO_TIMEOUT + 10,
            stream=True,
            allow_redirects=False,
        )
        if response.status_code == 429:
            response.close()
            return [{"error": "overpass rate limit (429)"}]
        if response.status_code >= 300:
            status = response.status_code
            response.close()
            return [{"error": f"overpass HTTP {status}"}]
        data = _bounded_json(response)
    except requests.exceptions.Timeout:
        return [{"error": "overpass timeout"}]
    except Exception as exc:
        return [{"error": f"overpass request failed: {type(exc).__name__}"}]

    elements = data.get("elements", []) if isinstance(data, dict) else []
    items = []
    for element in elements[:NEARBY_MAX]:
        tags = element.get("tags", {})
        name = tags.get("name") or tags.get("name:ru") or tags.get("name:en")
        if not name:
            continue

        center = element.get("center", {}) or {}
        el_lat = element.get("lat", center.get("lat"))
        el_lon = element.get("lon", center.get("lon"))
        distance = None
        if el_lat is not None and el_lon is not None:
            try:
                distance = round(_haversine(lat, lon, float(el_lat), float(el_lon)), 1)
            except (TypeError, ValueError):
                distance = None

        category = None
        subtype = None
        for key in NEARBY_CATEGORIES:
            if key in tags:
                category = key
                subtype = tags[key]
                break

        items.append({
            "name": name,
            "category": category,
            "subtype": subtype,
            "distance_m": distance,
            "lat": el_lat,
            "lon": el_lon,
        })

    items.sort(key=lambda item: item["distance_m"] if item["distance_m"] is not None else 1e9)
    return items


def _haversine(lat1, lon1, lat2, lon2):
    radius = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.atan2(math.sqrt(a), math.sqrt(1 - a))
