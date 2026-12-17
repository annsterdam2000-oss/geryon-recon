"""Agent-side adapters from the legacy module functions to the 2.x SDK."""

from geryon_core import ModuleContext, ModuleManifest, ModuleRegistry, ModuleResult, TargetRef
from modules import MODULE_FUNCS


def build_agent_registry() -> ModuleRegistry:
    registry = ModuleRegistry()
    for name, function in MODULE_FUNCS.items():
        def handler(context: ModuleContext, _function=function, _name=name):
            if _name == "http_check":
                # Явная цель из конверта важнее одноимённого параметра адаптера.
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
                capabilities=["read-only", "structured-result"],
            ),
            handler,
        )
    return registry


def _safe_name(name: str) -> str:
    return name.replace("_", " ")
