# agent/modules/ip.py
"""Public IP metadata lookup, compatible with both 1.x and the 2.x SDK."""

import dns.resolver
import dns.reversename
import ipaddress
import json
import requests

from geryon_core import ModuleContext


def _target_value(target: str | ModuleContext) -> str:
    """Extract the same plain target from either the legacy or SDK call shape."""
    value = target.target.value if isinstance(target, ModuleContext) else target
    if not isinstance(value, str) or not value.strip():
        raise ValueError("IP target must be a non-empty string")
    return value.strip()


def module_ip(target: str | ModuleContext) -> dict:
    target = _target_value(target)
    try:
        address = ipaddress.ip_address(target)
    except ValueError:
        return {"target": target, "error": "target must be an IP address"}
    if not address.is_global:
        return {"target": target, "error": "target must be a public IP address"}
    target = str(address)
    result = {"target": target}

    # --- 1. Гео/провайдер через ip-api.com ---
    try:
        response = requests.get(
            f"http://ip-api.com/json/{target}",
            params={
                "fields": "status,message,country,countryCode,region,regionName,"
                          "city,zip,lat,lon,timezone,isp,org,as,asname,"
                          "mobile,proxy,hosting,query"
            },
            timeout=10,
            stream=True,
            allow_redirects=False,
        )

        if response.status_code == 429:
            response.close()
            result["geo_error"] = "ip-api rate limit (429)"
        elif response.status_code != 200:
            status_code = response.status_code
            response.close()
            result["geo_error"] = f"ip-api HTTP {status_code}"
        else:
            try:
                chunks = []
                size = 0
                for chunk in response.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > 256 * 1024:
                        raise ValueError("ip-api response exceeds 256 KiB")
                    chunks.append(chunk)
                data = json.loads(b"".join(chunks).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("invalid response shape")
                if data.get("status") == "success":
                    result["geo"] = {
                        "country": data.get("country"),
                        "country_code": data.get("countryCode"),
                        "region": data.get("regionName"),
                        "city": data.get("city"),
                        "zip": data.get("zip"),
                        "lat": data.get("lat"),
                        "lon": data.get("lon"),
                        "timezone": data.get("timezone"),
                    }
                    result["network"] = {
                        "isp": data.get("isp"),
                        "org": data.get("org"),
                        "as": data.get("as"),
                        "asname": data.get("asname"),
                        "mobile": data.get("mobile"),
                        "proxy": data.get("proxy"),
                        "hosting": data.get("hosting"),
                    }
                else:
                    result["geo_error"] = data.get("message", "unknown error")
            except (ValueError, UnicodeDecodeError) as exc:
                result["geo_error"] = (
                    str(exc) if "exceeds" in str(exc) else "invalid JSON from ip-api"
                )
            finally:
                response.close()

    except requests.exceptions.Timeout:
        result["geo_error"] = "ip-api timeout"
    except Exception as exc:
        result["geo_error"] = f"ip-api request failed: {type(exc).__name__}"

    # --- 2. Reverse DNS (PTR) ---
    try:
        rev = dns.reversename.from_address(target)
        answers = dns.resolver.resolve(rev, "PTR", lifetime=5)
        result["ptr"] = [str(r).rstrip(".") for r in answers]
    except Exception:
        result["ptr"] = []

    # --- 3. Whois по IP через ipwhois ---
    try:
        from ipwhois import IPWhois
        obj = IPWhois(target)
        whois_data = obj.lookup_rdap(depth=1)

        net = whois_data.get("network", {}) or {}
        result["whois"] = {
            "netname": net.get("name"),
            "cidr": net.get("cidr"),
            "country": net.get("country"),
            "start_address": net.get("start_address"),
            "end_address": net.get("end_address"),
            "registered": net.get("events", [{}])[0].get("timestamp") if net.get("events") else None,
            "description": net.get("remarks"),
            "asn": whois_data.get("asn"),
            "asn_description": whois_data.get("asn_description"),
            "asn_country": whois_data.get("asn_country_code"),
        }
    except Exception as e:
        result["whois_error"] = str(e)

    return result


# The registry passes ModuleContext to this module on the v2 execution path.
# The function still accepts a string for legacy 1.x callers.
module_ip.__geryon_context_api__ = True
