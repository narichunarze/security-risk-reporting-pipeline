"""End-to-end run: extract Jira findings (incremental) and Confluence risk exceptions -> quality
checks -> load -> star schema -> CSV export.

Usage:
    python -m src.pipeline --demo            # synthetic data, no Jira account needed
    python -m src.pipeline                   # incremental load from Jira Cloud
    python -m src.pipeline --full            # ignore the watermark and reload everything
"""
from __future__ import annotations

import argparse
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import quality, warehouse
from .exceptions import normalize_exception
from .transform import fields_to_request, normalize_issue

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("pipeline")


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=[
        logging.StreamHandler(),
        logging.FileHandler(log_dir / "pipeline.log", encoding="utf-8"),
    ])


def load_settings() -> dict:
    return json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))


def read_watermark(path: Path) -> str | None:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")).get("last_updated_utc")
    return None


def write_watermark(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"last_updated_utc": value}, indent=2), encoding="utf-8")


def make_client(demo: bool):
    if demo:
        from .demo_data import DemoJiraClient
        return DemoJiraClient()
    from .jira_client import JiraClient
    from .secrets_provider import get_secret
    return JiraClient(get_secret("JIRA_BASE_URL"), get_secret("JIRA_EMAIL"), get_secret("JIRA_API_TOKEN"))


def make_confluence_client(demo: bool):
    if demo:
        from .demo_data import DemoConfluenceClient
        return DemoConfluenceClient()
    from .confluence_client import ConfluenceClient
    from .secrets_provider import get_secret
    return ConfluenceClient(get_secret("JIRA_BASE_URL"), get_secret("JIRA_EMAIL"), get_secret("JIRA_API_TOKEN"))


def load_exceptions(conn, settings: dict, confluence_client, demo: bool) -> tuple[list[dict], list[tuple]]:
    """Read risk-exception pages from Confluence. A failure here is reported, not fatal."""
    space = settings.get("confluence_space_key")
    if not space:
        return [], []
    try:
        client = confluence_client or make_confluence_client(demo)
        base = "" if demo else getattr(client, "base_url", "")
        pages = list(client.pages(space, page_size=settings.get("confluence_page_size", 25)))
    except Exception as exc:  # network, auth or missing space
        log.error("Confluence extraction failed: %s", exc)
        return [], [("confluence_extraction", "FAIL", 0, str(exc)[:200])]
    records = [r for r in (normalize_exception(p, settings["exception_properties"], base) for p in pages) if r]
    log.info("Confluence: %d pages read, %d risk exceptions found", len(pages), len(records))
    known = {k for (k,) in conn.execute("SELECT issue_key FROM stg_findings")}
    return records, quality.check_exceptions(records, known)


def run(demo: bool = False, full: bool = False, client=None, root: Path = ROOT,
        confluence_client=None) -> dict:
    settings = load_settings()
    if demo:
        # Keep synthetic data apart from the real Jira warehouse and exports.
        settings.update(warehouse_path="data/demo/warehouse.db", export_dir="data/demo/exports",
                        state_path="data/demo/state/watermark.json")
    state_path = root / settings["state_path"]
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(timezone.utc)
    client = client or make_client(demo)
    conn = warehouse.connect(str(root / settings["warehouse_path"]))

    project_jql = f'project = {settings["jira_project_key"]}'
    watermark = None if full else read_watermark(state_path)
    if watermark:
        # Small overlap so edits made during the previous run are not missed; upserts make it idempotent.
        since = datetime.fromisoformat(watermark) - timedelta(minutes=settings["incremental_overlap_minutes"])
        # Watermarks are stored in UTC; JQL dates are read in the API user's profile time zone.
        since = since.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(settings["jira_user_timezone"]))
        jql = f'{project_jql} AND updated >= "{since:%Y-%m-%d %H:%M}" ORDER BY updated ASC'
        mode = "incremental"
    else:
        jql = f"{project_jql} ORDER BY updated ASC"
        mode = "full"
    log.info("Run %s (%s%s): %s", run_id, mode, ", demo" if demo else "", jql)

    field_ids = client.field_ids_by_name()
    missing = [n for n in settings["custom_fields"].values() if n not in field_ids]
    if missing:
        log.warning("Custom fields not found in Jira: %s", missing)

    raw = list(client.search(jql, fields_to_request(field_ids, settings["custom_fields"]),
                             page_size=settings["page_size"]))
    records = [normalize_issue(i, field_ids, settings["custom_fields"]) for i in raw]
    records, dq = quality.check_batch(records)
    upserted = warehouse.upsert_findings(conn, records)
    dq.append(quality.reconcile(conn, client.approximate_count(project_jql)))
    exceptions, exception_dq = load_exceptions(conn, settings, confluence_client, demo)
    dq.extend(exception_dq)
    quality.save_results(conn, run_id, dq)

    warehouse.build_star(conn, settings["sla_days_by_severity"], str(root / "config" / "teams.csv"))
    warehouse.build_exceptions(conn, exceptions)

    new_watermark = max((r["updated_at"] for r in records if r["updated_at"]), default=watermark)
    if new_watermark:
        write_watermark(state_path, new_watermark)

    status = "FAILED_DQ" if any(r[1] == "FAIL" for r in dq) else "SUCCESS"
    conn.execute("INSERT INTO etl_runs VALUES (?,?,?,?,?,?,?,?,?)", (
        run_id, mode, started.isoformat(timespec="seconds"),
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
        watermark, new_watermark, len(raw), upserted, status))
    conn.commit()
    paths = warehouse.export_csv(conn, str(root / settings["export_dir"]))
    (root / settings["export_dir"]).joinpath("risk_config.csv").write_text(
        (root / "config" / "risk_config.csv").read_text(encoding="utf-8"), encoding="utf-8")
    log.info("Run %s finished: extracted=%d upserted=%d status=%s exports=%d files",
             run_id, len(raw), upserted, status, len(paths) + 1)
    conn.close()
    return {"run_id": run_id, "mode": mode, "extracted": len(raw), "upserted": upserted,
            "exceptions": len(exceptions), "status": status}


def main() -> None:
    parser = argparse.ArgumentParser(description="Security findings reporting pipeline")
    parser.add_argument("--demo", action="store_true", help="use synthetic data instead of Jira Cloud")
    parser.add_argument("--full", action="store_true", help="ignore the watermark and reload everything")
    args = parser.parse_args()
    setup_logging(ROOT / "logs")
    result = run(demo=args.demo, full=args.full)
    # Data quality failures are reported, not fatal: the dashboard shows them on its DQ page.
    print(json.dumps(result))


if __name__ == "__main__":
    main()
