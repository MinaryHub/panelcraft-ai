"""Revision snapshots and the engineering change (ECN) comparison between two of them."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from backend.models import ComputedDesign, DocumentLanguage, RevisionRecord

_LOAD_FIELDS = {
    "name": "Name",
    "load_type": "Type",
    "power_kw": "Power (kW)",
    "quantity": "Quantity",
    "voltage": "Voltage (V)",
    "phases": "Phases",
    "cable_length_m": "Cable (m)",
    "power_factor": "Power factor",
    "efficiency": "Efficiency",
    "demand_factor": "Demand factor",
    "safety_level": "Safety level",
    "has_surge_suppressor": "Surge suppressor",
    "has_emi_filter": "EMI filter",
}


_STATUS_KO = {"Draft": "작성 중", "In Review": "검토 중", "Released": "승인"}
MIN_REASON_LENGTH = 10


def document_status(language: DocumentLanguage, revision: Optional[RevisionRecord] = None) -> str:
    """One line about what a document is worth, printed on each of them."""
    korean = language == "ko"
    if revision is None:
        return "작업본, 승인되지 않음" if korean else "Working copy, not released"
    status = _STATUS_KO[revision.status] if korean else revision.status
    parts = [revision.version_tag, status]
    if revision.released_at:
        parts.append(f"{revision.released_by} {revision.released_at[:10]}".strip())
    if revision.release_reason:
        count, reason = revision.error_count, revision.release_reason
        parts.append(f"검증 오류 {count}건 예외 승인: {reason}" if korean else f"Released with {count} open errors: {reason}")
    return " · ".join(parts)


def snapshot_of(design: ComputedDesign) -> dict[str, Any]:
    project = design.project
    return {
        "settings": project.settings.model_dump(),
        "loads": [unit.model_dump() for unit in project.loads],
        "layout_overrides": project.layout_overrides,
        "bom": [item.model_dump() for item in design.bom],
    }


def _by_key(rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    """Index rows. A repeated key gets a suffix, so that no row is silently left out."""
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        name, n = str(row[key]), 2
        while name in result:
            name, n = f"{row[key]} #{n}", n + 1
        result[name] = row
    return result


def _load_changes(base: dict[str, dict[str, Any]], target: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for tag, new in target.items():
        old = base.get(tag)
        if old is None:
            changes.append({"type": "ADDED", "tag": tag, "detail": f"{new['name']} ({new['power_kw']}kW × {new['quantity']})"})
            continue
        # A field missing on one side was introduced later and is not a design change.
        diffs = [
            f"{label} {old[field]} → {new[field]}"
            for field, label in _LOAD_FIELDS.items()
            if field in old and field in new and old[field] != new[field]
        ]
        if diffs:
            changes.append({"type": "MODIFIED", "tag": tag, "detail": ", ".join(diffs)})
    changes.extend(
        {"type": "REMOVED", "tag": tag, "detail": f"{old['name']} removed"} for tag, old in base.items() if tag not in target
    )
    return changes


def _bom_quantities(rows: list[dict[str, Any]]) -> dict[tuple[str, str], tuple[int, str]]:
    quantities: dict[tuple[str, str], int] = defaultdict(int)
    specs: dict[tuple[str, str], str] = {}
    for row in rows:
        key = (row.get("manufacturer", ""), row["part_number"])
        quantities[key] += row["quantity"]
        specs.setdefault(key, row["spec"])
    return {key: (quantity, specs[key]) for key, quantity in quantities.items()}


def _bom_changes(base_rows: list[dict[str, Any]], target_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    base, target = _bom_quantities(base_rows), _bom_quantities(target_rows)
    changes: list[dict[str, Any]] = []
    for key in [*target, *(k for k in base if k not in target)]:
        old, new = base.get(key), target.get(key)
        delta = (new[0] if new else 0) - (old[0] if old else 0)
        if old and new and delta == 0:
            continue
        kind = "ADDED" if old is None else ("REMOVED" if new is None else "MODIFIED")
        spec = (new or old or (0, ""))[1]
        changes.append({"type": kind, "part_number": key[1], "manufacturer": key[0], "spec": spec, "qty_delta": f"{delta:+d}"})
    return changes


def diff_revisions(base_rev: RevisionRecord, target_rev: RevisionRecord) -> dict[str, Any]:
    base, target = base_rev.snapshot_json, target_rev.snapshot_json
    old_settings, new_settings = base.get("settings", {}), target.get("settings", {})
    return {
        "base_version": base_rev.version_tag,
        "target_version": target_rev.version_tag,
        "bom_cost_delta_krw": target_rev.bom_total_krw - base_rev.bom_total_krw,
        "io_points_delta": target_rev.total_io_points - base_rev.total_io_points,
        "setting_changes": [
            {"field": field, "from": old_settings[field], "to": value}
            for field, value in new_settings.items()
            if field in old_settings and old_settings[field] != value
        ],
        "load_changes": _load_changes(_by_key(base.get("loads", []), "tag"), _by_key(target.get("loads", []), "tag")),
        "bom_changes": _bom_changes(base.get("bom", []), target.get("bom", [])),
    }
