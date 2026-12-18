"""Create fictitious risk-exception pages in Confluence for open Jira findings (one-time setup).

Prerequisites (see docs/runbook.md): Confluence on the same Atlassian site and a space with
the key from `confluence_space_key` in config/settings.json. Usage:
    python -m src.seed_confluence
"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

from .confluence_client import ConfluenceClient
from .demo_data import generate_exception_specs
from .exceptions import exception_page_html
from .jira_client import JiraClient
from .secrets_provider import get_secret

log = logging.getLogger("seed_confluence")
ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    creds = (get_secret("JIRA_BASE_URL"), get_secret("JIRA_EMAIL"), get_secret("JIRA_API_TOKEN"))
    jira, confluence = JiraClient(*creds), ConfluenceClient(*creds)

    team_field = jira.field_ids_by_name().get(settings["custom_fields"]["owner_team"])
    jql = f'project = {settings["jira_project_key"]} AND statusCategory != Done ORDER BY key ASC'
    open_findings = [(i["key"], ((i["fields"].get(team_field) or {}).get("value")))
                     for i in jira.search(jql, ["summary", team_field] if team_field else ["summary"])]
    specs = generate_exception_specs(open_findings, date.today())

    space_id = confluence.space_id(settings["confluence_space_key"])
    for s in specs:
        html = exception_page_html(s["issue_key"], s["owner_team"], s["expires_on"], s["approval"],
                                   s["approver"], s["justification"])
        page = confluence.create_page(space_id, f"Risk exception: {s['issue_key']}", html)
        log.info("Created page %s for %s (%s)", page.get("id"), s["issue_key"], s["approval"])


if __name__ == "__main__":
    main()
