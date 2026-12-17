"""Deterministic summaries and comparisons for stored reconnaissance results."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from datetime import timezone
from typing import Iterable

from .contracts import ResultEnvelope


def _normalized_identifier(entity_type: str, value: str) -> str:
    """Normalize only identifier classes with well-defined case-insensitivity."""
    kind = entity_type.strip().casefold()
    text = value.strip()
    if kind in {"domain", "hostname", "host", "fqdn"}:
        return text.rstrip(".").casefold()
    if kind == "email" and "@" in text:
        local, domain = text.rsplit("@", 1)
        return f"{local}@{domain.casefold()}"
    # Usernames, keys, phone strings and unknown identifier types remain exact.
    return text




def summarize_results(results: Iterable[ResultEnvelope]) -> dict:
    items = list(results)
    by_module = Counter(item.module for item in items)
    by_status = Counter(item.status for item in items)
    by_target = Counter((item.target.type, item.target.value) for item in items)
    by_day = Counter(item.created_at.astimezone(timezone.utc).date().isoformat() for item in items)
    return {
        "total": len(items),
        "by_module": dict(sorted(by_module.items())),
        "by_status": dict(sorted(by_status.items())),
        "by_target": [
            {"type": key[0], "value": key[1], "count": count}
            for key, count in sorted(by_target.items())
        ],
        "timeline": [
            {"date": day, "count": count} for day, count in sorted(by_day.items())
        ],
        "result_ids": [str(item.result_id) for item in items],
    }


def compare_result_sets(
    left: Iterable[ResultEnvelope], right: Iterable[ResultEnvelope]
) -> dict:
    """Compare result sets by stable (target type, exact normalized value, module).

    This reports record-level presence only; it does not claim that matching
    strings prove two real-world identities are the same person or entity.
    """
    left_items = list(left)
    right_items = list(right)

    def keys(items):
        return {(item.target.type.casefold(), _normalized_identifier(item.target.type, item.target.value), item.module) for item in items}

    left_keys = keys(left_items)
    right_keys = keys(right_items)
    added = sorted(right_keys - left_keys)
    removed = sorted(left_keys - right_keys)
    unchanged = sorted(left_keys & right_keys)

    def render(key):
        return {"target_type": key[0], "target": key[1], "module": key[2]}

    return {
        "left_count": len(left_items),
        "right_count": len(right_items),
        "added": [render(key) for key in added],
        "removed": [render(key) for key in removed],
        "unchanged": [render(key) for key in unchanged],
        "added_count": len(added),
        "removed_count": len(removed),
        "unchanged_count": len(unchanged),
    }



def build_entity_graph(results: Iterable[ResultEnvelope]) -> dict:
    """Build a conservative graph from targets and explicitly typed module data.

    Arbitrary strings are never promoted to entities. Nodes represent observed
    identifiers, not verified real-world identities. Edges are accepted only
    from explicit data.relations entries that reference known nodes.
    """
    nodes: dict[str, dict] = {}
    pending_relations: list[tuple[str, str, str, str]] = []

    def add_entity(entity_type: str, value: str, result: ResultEnvelope) -> str:
        normalized_type = entity_type.strip().casefold()
        normalized_value = _normalized_identifier(normalized_type, value)
        if not normalized_type or not normalized_value:
            return ""
        identity_key = f"{normalized_type}\\0{normalized_value}"
        node_id = sha256(identity_key.encode("utf-8")).hexdigest()[:20]
        node = nodes.setdefault(node_id, {
            "id": node_id,
            "type": normalized_type,
            "value": value.strip(),
            "observations": [],
        })
        observation = {
            "result_id": str(result.result_id),
            "module": result.module,
            "observed_at": result.created_at.isoformat(),
        }
        if observation not in node["observations"]:
            node["observations"].append(observation)
        return node_id

    for result in results:
        add_entity(result.target.type, result.target.value, result)
        raw_entities = result.data.get("entities", [])
        if isinstance(raw_entities, list):
            for entity in raw_entities:
                if not isinstance(entity, dict):
                    continue
                entity_type = entity.get("type")
                value = entity.get("value")
                if isinstance(entity_type, str) and isinstance(value, str):
                    add_entity(entity_type, value, result)

        raw_relations = result.data.get("relations", [])
        if isinstance(raw_relations, list):
            for relation in raw_relations:
                if not isinstance(relation, dict):
                    continue
                source = relation.get("source")
                target = relation.get("target")
                relation_type = relation.get("type")
                if not isinstance(source, dict) or not isinstance(target, dict):
                    continue
                if not isinstance(relation_type, str) or not relation_type.strip():
                    continue
                if not all(isinstance(value, str) for value in (
                    source.get("type"), source.get("value"),
                    target.get("type"), target.get("value"),
                )):
                    continue
                source_type = source['type'].strip().casefold()
                source_key = f"{source_type}\\0{_normalized_identifier(source_type, source['value'])}"
                target_type = target['type'].strip().casefold()
                target_key = f"{target_type}\\0{_normalized_identifier(target_type, target['value'])}"
                pending_relations.append((source_key, target_key, relation_type.strip(), str(result.result_id)))

    key_to_id = {
        f"{node['type']}\\0{_normalized_identifier(node['type'], node['value'])}": node_id
        for node_id, node in nodes.items()
    }
    edge_map: dict[tuple[str, str, str], dict] = {}
    for source_key, target_key, relation_type, result_id in pending_relations:
        source_id = key_to_id.get(source_key)
        target_id = key_to_id.get(target_key)
        if not source_id or not target_id:
            continue
        edge_key = (source_id, target_id, relation_type.casefold())
        edge = edge_map.setdefault(edge_key, {
            "source": source_id,
            "target": target_id,
            "type": relation_type,
            "observed_in": [],
        })
        if result_id not in edge["observed_in"]:
            edge["observed_in"].append(result_id)

    edges = list(edge_map.values())
    return {
        "nodes": sorted(nodes.values(), key=lambda node: (node["type"], node["value"].casefold())),
        "edges": sorted(edges, key=lambda edge: (edge["type"], edge["source"], edge["target"])),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "resolution_note": "Совпадение идентификаторов не доказывает совпадение реальных лиц или объектов.",
    }
