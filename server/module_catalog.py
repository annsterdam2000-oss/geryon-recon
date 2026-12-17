"""Single server-side module catalog used by task validation and API v2."""

from config import SIMPLE_MODULES
from sites import COMPOSITE_MODULES
from geryon_core.contracts import ModuleManifest
from geryon_core.registry import ModuleCatalog


def build_module_catalog() -> ModuleCatalog:
    names = sorted(set(SIMPLE_MODULES) | set(COMPOSITE_MODULES) | {"http_check"})
    return ModuleCatalog(
        ModuleManifest(
            name=name,
            version="legacy-1.x",
            category="composite" if name in COMPOSITE_MODULES else "module",
            description="Модуль совместимого контура Geryon Recon 1.x.",
            safety_profile="public-data-read-only",
            enabled=name != "http_check",
        )
        for name in names
    )


MODULE_CATALOG = build_module_catalog()
