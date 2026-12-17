"""Agent capability compatibility helpers."""

from __future__ import annotations


def supports_module(
    advertised_modules: list[str],
    module_versions: dict[str, str],
    module_name: str,
    required_version: str,
) -> bool:
    """Check module presence and exact version, while accepting legacy agents."""
    if module_name not in advertised_modules:
        return False
    advertised_version = module_versions.get(module_name)
    return not advertised_version or advertised_version == required_version
