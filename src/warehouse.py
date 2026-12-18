"""SQLite warehouse: incremental staging table plus a star schema rebuilt from it."""
from __future__ import annotations

import csv
import logging
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

SEVERITY_RANK = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}

STAGING_DDL = """
CREATE TABLE IF NOT EXISTS stg_findings (
    issue_key TEXT PRIMARY KEY,
    issue_id TEXT NOT NULL,
    summary TEXT, status TEXT, status_category TEXT, priority TEXT,
    created_at TEXT, updated_at TEXT, resolved_at TEXT,
    severity TEXT, cvss_score REAL, asset TEXT, asset_criticality INTEGER,
    finding_source TEXT, owner_team TEXT, labels TEXT,
    loaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS etl_runs (
    run_id TEXT PRIMARY KEY, mode TEXT, started_at TEXT, finished_at TEXT,
    watermark_from TEXT, watermark_to TEXT, extracted INTEGER, upserted INTEGER, status TEXT
);
CREATE TABLE IF NOT EXISTS dq_results (
    run_id TEXT, check_name TEXT, status TEXT, affected_rows INTEGER, detail TEXT
);
"""

STAGING_COLUMNS = ["issue_key", "issue_id", "summary", "status", "status_category", "priority",
                   "created_at", "updated_at", "resolved_at", "severity", "cvss_score", "asset",
                   "asset_criticality", "finding_source", "owner_team", "labels"]


def connect(path: str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(STAGING_DDL)
    return conn


def upsert_findings(conn: sqlite3.Connection, records: list[dict]) -> int:
    """Insert new findings and update changed ones (keyed on issue_key)."""
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    cols = STAGING_COLUMNS + ["loaded_at"]
    placeholders = ",".join("?" * len(cols))
    updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "issue_key")
    sql = (f"INSERT INTO stg_findings ({','.join(cols)}) VALUES ({placeholders}) "
           f"ON CONFLICT(issue_key) DO UPDATE SET {updates} "
           f"WHERE excluded.updated_at >= stg_findings.updated_at")
    rows = [[r.get(c) for c in STAGING_COLUMNS] + [now] for r in records]
    before = conn.total_changes
    conn.executemany(sql, rows)
    conn.commit()
    return conn.total_changes - before


def _date_key(ts: str | None) -> int | None:
    return int(ts[:10].replace("-", "")) if ts else None


def build_star(conn: sqlite3.Connection, sla_days: dict[str, int], teams_csv: str,
               as_of: date | None = None) -> None:
    """Rebuild dimensions and fact table from staging (cheap at portfolio scale, always consistent)."""
    as_of = as_of or date.today()
    cur = conn.cursor()
    cur.executescript("""
        DROP TABLE IF EXISTS fact_finding; DROP TABLE IF EXISTS dim_severity;
        DROP TABLE IF EXISTS dim_status; DROP TABLE IF EXISTS dim_asset;
        DROP TABLE IF EXISTS dim_team; DROP TABLE IF EXISTS dim_date;
        CREATE TABLE dim_severity (severity_key INTEGER PRIMARY KEY, severity TEXT, severity_rank INTEGER, sla_days INTEGER);
        CREATE TABLE dim_status (status_key INTEGER PRIMARY KEY, status TEXT, status_category TEXT);
        CREATE TABLE dim_asset (asset_key INTEGER PRIMARY KEY, asset TEXT, asset_criticality INTEGER);
        CREATE TABLE dim_team (team_key INTEGER PRIMARY KEY, owner_team TEXT, team_lead_email TEXT);
        CREATE TABLE dim_date (date_key INTEGER PRIMARY KEY, date TEXT, year INTEGER, month INTEGER,
                               month_name TEXT, year_month TEXT, week_of_year INTEGER);
        CREATE TABLE fact_finding (
            issue_key TEXT PRIMARY KEY, summary TEXT, finding_source TEXT, cvss_score REAL,
            severity_key INTEGER, status_key INTEGER, asset_key INTEGER, team_key INTEGER,
            created_date_key INTEGER, resolved_date_key INTEGER, sla_due_date_key INTEGER,
            is_open INTEGER, days_open INTEGER, days_overdue INTEGER, sla_breached INTEGER,
            resolution_days INTEGER
        );
    """)

    sev_rows = [("Unknown", 0, None)] + sorted(
        ((s, SEVERITY_RANK.get(s, 0), d) for s, d in sla_days.items()), key=lambda r: -r[1])
    cur.executemany("INSERT INTO dim_severity (severity, severity_rank, sla_days) VALUES (?,?,?)", sev_rows)
    cur.execute("""INSERT INTO dim_status (status, status_category)
                   SELECT DISTINCT COALESCE(status,'Unknown'), COALESCE(status_category,'Unknown') FROM stg_findings""")
    cur.execute("""INSERT INTO dim_asset (asset, asset_criticality)
                   SELECT COALESCE(asset,'Unknown'), MAX(asset_criticality) FROM stg_findings
                   GROUP BY COALESCE(asset,'Unknown')""")

    leads = {}
    if Path(teams_csv).exists():
        with open(teams_csv, newline="", encoding="utf-8") as fh:
            leads = {r["owner_team"]: r["team_lead_email"] for r in csv.DictReader(fh)}
    teams = {r[0] for r in cur.execute("SELECT DISTINCT COALESCE(owner_team,'Unassigned') FROM stg_findings")}
    cur.executemany("INSERT INTO dim_team (owner_team, team_lead_email) VALUES (?,?)",
                    [(t, leads.get(t)) for t in sorted(teams)])

    lookups = {
        "severity": dict(cur.execute("SELECT severity, severity_key FROM dim_severity")),
        "sla": dict(cur.execute("SELECT severity, sla_days FROM dim_severity")),
        "status": dict(cur.execute("SELECT status, status_key FROM dim_status")),
        "asset": dict(cur.execute("SELECT asset, asset_key FROM dim_asset")),
        "team": dict(cur.execute("SELECT owner_team, team_key FROM dim_team")),
    }

    facts, dates = [], set()
    for row in cur.execute("SELECT * FROM stg_findings").fetchall():
        r = dict(zip([c[0] for c in cur.description], row))
        created = datetime.fromisoformat(r["created_at"]).date() if r["created_at"] else None
        resolved = datetime.fromisoformat(r["resolved_at"]).date() if r["resolved_at"] else None
        is_open = int(r["status_category"] != "Done")
        sev = r["severity"] if r["severity"] in lookups["severity"] else "Unknown"
        sla = lookups["sla"].get(sev)
        due = created + timedelta(days=sla) if created and sla else None
        end = resolved or as_of
        days_open = (end - created).days if created else None
        days_overdue = max((end - due).days, 0) if due else 0
        for d in (created, resolved):  # SLA due dates are not related to dim_date, so they do not extend it
            if d:
                dates.add(d)
        facts.append((
            r["issue_key"], r["summary"], r["finding_source"], r["cvss_score"],
            lookups["severity"][sev],
            lookups["status"][r["status"] or "Unknown"],
            lookups["asset"][r["asset"] or "Unknown"],
            lookups["team"][r["owner_team"] or "Unassigned"],
            _date_key(r["created_at"]), _date_key(r["resolved_at"]),
            int(due.strftime("%Y%m%d")) if due else None,
            is_open, days_open, days_overdue, int(days_overdue > 0),
            (resolved - created).days if resolved and created else None,
        ))
    cur.executemany(f"INSERT INTO fact_finding VALUES ({','.join('?' * 16)})", facts)

    if dates:
        d, last = min(dates), max(max(dates), as_of)
        cal = []
        while d <= last:
            cal.append((int(d.strftime("%Y%m%d")), d.isoformat(), d.year, d.month, d.strftime("%b"),
                        d.strftime("%Y-%m"), int(d.strftime("%V"))))
            d += timedelta(days=1)
        cur.executemany("INSERT INTO dim_date VALUES (?,?,?,?,?,?,?)", cal)
    conn.commit()
    log.info("Star schema rebuilt: %d facts, %d dates", len(facts), len(dates))


def build_exceptions(conn: sqlite3.Connection, records: list[dict], as_of: date | None = None) -> None:
    """Rebuild fact_exception from the current Confluence pages (a full snapshot every run)."""
    from .exceptions import exception_status
    as_of = as_of or date.today()
    conn.executescript("""
        DROP TABLE IF EXISTS fact_exception;
        CREATE TABLE fact_exception (
            page_id TEXT PRIMARY KEY, issue_key TEXT, title TEXT, owner_team TEXT, approval TEXT,
            approver TEXT, expires_on TEXT, exception_status TEXT, is_active INTEGER, is_expired INTEGER,
            days_to_expiry INTEGER, page_url TEXT
        );
    """)
    rows = []
    for r in records:
        st = exception_status(r, as_of)
        days = (date.fromisoformat(r["expires_on"]) - as_of).days if r.get("expires_on") else None
        rows.append((r["page_id"], r.get("issue_key"), r.get("title"), r.get("owner_team"), r.get("approval"),
                     r.get("approver"), r.get("expires_on"), st, int(st == "Active"), int(st == "Expired"),
                     days, r.get("page_url")))
    conn.executemany(f"INSERT INTO fact_exception VALUES ({','.join('?' * 12)})", rows)
    conn.commit()
    log.info("Risk exceptions loaded: %d", len(rows))


EXPORT_TABLES = ["fact_finding", "fact_exception", "dim_severity", "dim_status", "dim_asset", "dim_team", "dim_date",
                 "dq_results", "etl_runs"]


def export_csv(conn: sqlite3.Connection, export_dir: str) -> list[Path]:
    out = Path(export_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for table in EXPORT_TABLES:
        cur = conn.execute(f"SELECT * FROM {table}")
        path = out / f"{table}.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([c[0] for c in cur.description])
            w.writerows(cur.fetchall())
        paths.append(path)
    return paths
