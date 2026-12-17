"""Data quality and reconciliation checks. Results are stored per run in dq_results."""
from __future__ import annotations

import logging
import sqlite3
from collections import Counter

log = logging.getLogger(__name__)

REQUIRED = ["severity", "asset", "owner_team"]


def check_batch(records: list[dict]) -> tuple[list[dict], list[tuple]]:
    """Validate an extracted batch. Returns (deduplicated records, results)."""
    results = []
    counts = Counter(r["issue_key"] for r in records)
    dupes = [k for k, n in counts.items() if n > 1]
    results.append(("duplicate_issue_keys_in_batch", "WARN" if dupes else "PASS", len(dupes),
                    ", ".join(dupes[:10])))
    # Keep the most recently updated version of each duplicate.
    latest: dict[str, dict] = {}
    for r in records:
        prev = latest.get(r["issue_key"])
        if prev is None or (r["updated_at"] or "") >= (prev["updated_at"] or ""):
            latest[r["issue_key"]] = r
    deduped = list(latest.values())

    for field in REQUIRED:
        missing = [r["issue_key"] for r in deduped if not r.get(field)]
        results.append((f"missing_{field}", "FAIL" if missing else "PASS", len(missing),
                        ", ".join(missing[:10])))

    bad_cvss = [r["issue_key"] for r in deduped
                if r.get("cvss_score") is not None and not 0 <= r["cvss_score"] <= 10]
    results.append(("cvss_out_of_range", "FAIL" if bad_cvss else "PASS", len(bad_cvss), ", ".join(bad_cvss[:10])))

    bad_dates = [r["issue_key"] for r in deduped
                 if r.get("resolved_at") and r.get("created_at") and r["resolved_at"] < r["created_at"]]
    results.append(("resolved_before_created", "FAIL" if bad_dates else "PASS", len(bad_dates),
                    ", ".join(bad_dates[:10])))
    return deduped, results


def reconcile(conn: sqlite3.Connection, source_count: int) -> tuple:
    """Compare the number of findings in the source project with the warehouse."""
    loaded = conn.execute("SELECT COUNT(*) FROM stg_findings").fetchone()[0]
    diff = source_count - loaded
    # Jira's count endpoint is approximate, so allow a 1% tolerance.
    status = "PASS" if abs(diff) <= max(1, round(source_count * 0.01)) else "FAIL"
    return ("reconciliation_source_vs_warehouse", status, abs(diff),
            f"source={source_count} warehouse={loaded}")


def save_results(conn: sqlite3.Connection, run_id: str, results: list[tuple]) -> None:
    conn.executemany("INSERT INTO dq_results VALUES (?,?,?,?,?)", [(run_id, *r) for r in results])
    conn.commit()
    for name, status, n, detail in results:
        level = logging.WARNING if status != "PASS" else logging.INFO
        log.log(level, "DQ %-38s %-4s affected=%d %s", name, status, n, detail)
