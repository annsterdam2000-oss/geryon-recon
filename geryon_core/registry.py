"""In-memory module catalog used by the 2.x application layer."""

from __future__ import annotations

from collections.abc import Iterable

from .contracts import ModuleManifest


class ModuleRegistrationError(ValueError):
    """Raised when a module cannot be added to the catalog."""


class ModuleCatalog:
    """A small deterministic registry; persistence can be added behind this API."""

    def __init__(self, manifests: Iterable[ModuleManifest] = ()) -> None:
        self._modules: dict[str, ModuleManifest] = {}
        for manifest in manifests:
            self.register(manifest)

    def register(self, manifest: ModuleManifest) -> None:
        if manifest.name in self._modules:
            raise ModuleRegistrationError(
                f"module already registered: {manifest.name}"
            )
        self._modules[manifest.name] = manifest

    def replace(self, manifest: ModuleManifest) -> None:
        """Explicitly replace metadata for an existing module."""
        self._modules[manifest.name] = manifest

    def get(self, name: str) -> ModuleManifest:
        try:
            return self._modules[name]
        except KeyError as exc:
            raise KeyError(f"unknown module: {name}") from exc

    def list(self, *, enabled_only: bool = False) -> list[ModuleManifest]:
        items = self._modules.values()
        if enabled_only:
            items = (item for item in items if item.enabled)
        return sorted(items, key=lambda item: item.name)

    def compatible_with(self, agent_modules: dict[str, str]) -> list[ModuleManifest]:
        """Return enabled modules whose exact versions the agent advertises."""
        return [
            item
            for item in self.list(enabled_only=True)
            if agent_modules.get(item.name) == item.version
        ]

    def __len__(self) -> int:
        return len(self._modules)
