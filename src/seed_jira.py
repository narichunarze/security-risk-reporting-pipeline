"""Load the synthetic findings into a real Jira Cloud project (one-time setup).

Prerequisites (see docs/runbook.md): a project with key SEC and the six custom
fields from config/settings.json created in Jira. Usage:
    python -m src.seed_jira --count 120
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .demo_data import FIELD_IDS, generate_findings
from .jira_client import JiraClient
from .secrets_provider import get_secret

log = logging.getLogger("seed")
ROOT = Path(__file__).resolve().parent.parent


def to_issue_update(issue: dict, project_key: str, real_ids: dict[str, str]) -> dict:
    f = issue["fields"]
    fields = {
        "project": {"key": project_key},
        "issuetype": {"name": "Task"},
        "summary": f["summary"],
        "labels": f["labels"],
    }
    for name, demo_id in FIELD_IDS.items():
        value = f.get(demo_id)
        if value is not None and name in real_ids:
            fields[real_ids[name]] = value
    return {"fields": fields}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=120)
    args = parser.parse_args()
    settings = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    client = JiraClient(get_secret("JIRA_BASE_URL"), get_secret("JIRA_EMAIL"), get_secret("JIRA_API_TOKEN"))
    real_ids = client.field_ids_by_name()
    issues = generate_findings(args.count)[: args.count]
    updates = [to_issue_update(i, settings["jira_project_key"], real_ids) for i in issues]
    for start in range(0, len(updates), 50):  # bulk create accepts up to 50 issues per call
        result = client.create_issues_bulk(updates[start:start + 50])
        log.info("Created %d issues, %d errors", len(result.get("issues", [])), len(result.get("errors", [])))
    log.info("Seed done. Move some issues to In Progress / Done in Jira to get a realistic status mix.")


if __name__ == "__main__":
    main()
