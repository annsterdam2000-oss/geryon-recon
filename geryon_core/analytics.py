"""Deterministic summaries and comparisons for stored reconnaissance results."""

from __future__ import annotations

from collections import Counter
from datetime import timezone
from typing import Iterable

from .contracts import ResultEnvelope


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
        return {(item.target.type.casefold(), item.target.value.strip().casefold(), item.module) for item in items}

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
