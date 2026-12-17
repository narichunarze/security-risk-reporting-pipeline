"""Turn raw Jira issues into flat finding records."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

STANDARD_FIELDS = ["summary", "status", "priority", "created", "updated", "resolutiondate", "labels"]


def _parse_ts(value: str | None) -> str | None:
    """Jira timestamps look like 2026-12-01T10:15:30.000-0400; store UTC-naive ISO strings."""
    if not value:
        return None
    dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z")
    return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _option(value: Any) -> Any:
    """Select-list custom fields come back as {'value': 'High'}; numbers and text come back raw."""
    if isinstance(value, dict):
        return value.get("value") or value.get("name")
    return value


def normalize_issue(issue: dict, field_ids: dict[str, str], custom_fields: dict[str, str]) -> dict:
    f = issue.get("fields", {})

    def cf(logical: str):
        fid = field_ids.get(custom_fields[logical])
        return _option(f.get(fid)) if fid else None

    status = f.get("status") or {}
    criticality = cf("asset_criticality")
    cvss = cf("cvss_score")
    return {
        "issue_id": issue["id"],
        "issue_key": issue["key"],
        "summary": f.get("summary"),
        "status": status.get("name"),
        "status_category": (status.get("statusCategory") or {}).get("name"),
        "priority": (f.get("priority") or {}).get("name"),
        "created_at": _parse_ts(f.get("created")),
        "updated_at": _parse_ts(f.get("updated")),
        "resolved_at": _parse_ts(f.get("resolutiondate")),
        "severity": cf("severity"),
        "cvss_score": float(cvss) if cvss is not None else None,
        "asset": cf("asset"),
        "asset_criticality": int(float(criticality)) if criticality is not None else None,
        "finding_source": cf("finding_source"),
        "owner_team": cf("owner_team"),
        "labels": ",".join(f.get("labels") or []),
    }


def fields_to_request(field_ids: dict[str, str], custom_fields: dict[str, str]) -> list[str]:
    ids = [field_ids[name] for name in custom_fields.values() if name in field_ids]
    return STANDARD_FIELDS + ids
