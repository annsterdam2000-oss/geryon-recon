"""Agent-side adapters from legacy module functions to the 2.x SDK."""

from geryon_core import ModuleContext, ModuleManifest, ModuleRegistry, TargetRef
from modules import MODULE_FUNCS


def build_agent_registry() -> ModuleRegistry:
    registry = ModuleRegistry()
    for name, function in MODULE_FUNCS.items():
        context_api = getattr(function, "__geryon_context_api__", False)

        def handler(context: ModuleContext, _function=function, _name=name, _context_api=context_api):
            if _context_api:
                return _function(context)
            if _name == "http_check":
                # The canonical envelope target takes precedence over adapter parameters.
                task = {**context.parameters, "url": context.target.value}
                return _function(task)
            return _function(context.target.value)

        registry.register(
            ModuleManifest(
                name=name,
                version="legacy-1.x",
                category="module",
                description=f"Compatibility adapter for {_safe_name(name)}.",
                input_schema={
                    "type": "object",
                    "required": ["target"],
                    "properties": {
                        "target": {"type": "string", "minLength": 1},
                        "parameters": {"type": "object"},
                    },
                },
                output_schema={"type": "object"},
                timeout_seconds=300,
                safety_profile="public-data-read-only",
                capabilities=[
                    "read-only",
                    "structured-result",
                    "context-api-v2" if context_api else "legacy-adapter",
                ],
            ),
            handler,
        )
    return registry


def _safe_name(name: str) -> str:
    return name.replace("_", " ")
