"""Synthetic security findings shaped like Jira Cloud API responses.

Used by --demo mode (runs with no Jira account) and by seed_jira.py (loads the same
findings into a real Jira project). All data is fictitious.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone

FIELD_IDS = {
    "Severity": "customfield_10101",
    "CVSS Score": "customfield_10102",
    "Asset": "customfield_10103",
    "Asset Criticality": "customfield_10104",
    "Finding Source": "customfield_10105",
    "Owner Team": "customfield_10106",
}

ASSETS = {  # asset -> (criticality 1-5, owner team)
    "payments-api": (5, "Payments"), "customer-portal": (4, "Payments"),
    "identity-service": (5, "Identity"), "sso-gateway": (4, "Identity"),
    "data-lake": (4, "Data"), "reporting-db": (3, "Data"),
    "internal-wiki": (2, "Platform"), "ci-runners": (3, "Platform"), "marketing-site": (1, "Platform"),
}
SOURCES = ["SAST", "DAST", "Pentest", "Vulnerability Scanner", "Bug Bounty"]
SEVERITY_WEIGHTS = {"Critical": 0.08, "High": 0.22, "Medium": 0.42, "Low": 0.28}
CVSS_RANGE = {"Critical": (9.0, 10.0), "High": (7.0, 8.9), "Medium": (4.0, 6.9), "Low": (0.1, 3.9)}
TITLES = ["SQL injection in {a} search endpoint", "Reflected XSS on {a} login page",
          "Outdated TLS configuration on {a}", "Hard-coded secret found in {a} repository",
          "Broken access control in {a} admin route", "Vulnerable dependency in {a}",
          "Missing security headers on {a}", "Weak password policy on {a}",
          "Server-side request forgery in {a} webhook", "Insecure deserialization in {a}"]
STATUSES = {"To Do": "To Do", "In Progress": "In Progress", "Done": "Done"}


def _jira_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def generate_findings(n: int = 240, seed: int = 7, now: datetime | None = None) -> list[dict]:
    rng = random.Random(seed)
    now = now or datetime.now(timezone.utc)
    issues = []
    for i in range(1, n + 1):
        asset = rng.choice(list(ASSETS))
        crit, team = ASSETS[asset]
        sev = rng.choices(list(SEVERITY_WEIGHTS), weights=list(SEVERITY_WEIGHTS.values()))[0]
        created = now - timedelta(days=rng.randint(1, 270), hours=rng.randint(0, 23))
        status = rng.choices(list(STATUSES), weights=[0.35, 0.2, 0.45])[0]
        resolved = None
        if status == "Done":
            resolved = min(created + timedelta(days=rng.randint(1, 120)), now)
        updated = resolved or min(created + timedelta(days=rng.randint(0, 30)), now)
        lo, hi = CVSS_RANGE[sev]
        issues.append({
            "id": str(10000 + i),
            "key": f"SEC-{i}",
            "fields": {
                "summary": rng.choice(TITLES).format(a=asset),
                "status": {"name": status, "statusCategory": {"name": STATUSES[status]}},
                "priority": {"name": {"Critical": "Highest", "High": "High", "Medium": "Medium", "Low": "Low"}[sev]},
                "created": _jira_ts(created),
                "updated": _jira_ts(updated),
                "resolutiondate": _jira_ts(resolved) if resolved else None,
                "labels": ["security", rng.choice(SOURCES).lower().replace(" ", "-")],
                FIELD_IDS["Severity"]: {"value": sev},
                FIELD_IDS["CVSS Score"]: round(rng.uniform(lo, hi), 1),
                FIELD_IDS["Asset"]: {"value": asset},
                FIELD_IDS["Asset Criticality"]: crit,
                FIELD_IDS["Finding Source"]: {"value": rng.choice(SOURCES)},
                FIELD_IDS["Owner Team"]: {"value": team},
            },
        })
    # Deliberate defects so the data quality checks have something to catch.
    issues[5]["fields"][FIELD_IDS["Severity"]] = None
    issues[17]["fields"][FIELD_IDS["Owner Team"]] = None
    issues[30]["fields"][FIELD_IDS["CVSS Score"]] = 12.4
    issues.append(dict(issues[40]))  # duplicate record, as an API page overlap would produce
    return issues


class DemoJiraClient:
    """Drop-in stand-in for JiraClient that serves synthetic data and honours JQL 'updated >='."""

    def __init__(self, issues: list[dict] | None = None, page_size: int = 50):
        self.issues = issues if issues is not None else generate_findings()
        self.page_size = page_size

    def field_ids_by_name(self) -> dict[str, str]:
        return dict(FIELD_IDS)

    def _filter(self, jql: str) -> list[dict]:
        if 'updated >= "' not in jql:
            return self.issues
        since = jql.split('updated >= "')[1].split('"')[0]  # "yyyy-MM-dd HH:mm" (UTC in demo)
        cutoff = datetime.strptime(since, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        return [i for i in self.issues
                if datetime.strptime(i["fields"]["updated"], "%Y-%m-%dT%H:%M:%S.%f%z") >= cutoff]

    def approximate_count(self, jql: str) -> int:
        return len({i["key"] for i in self._filter(jql)})

    def search(self, jql: str, fields: list[str], page_size: int = 100):
        yield from self._filter(jql)


# ---------------------------------------------------------------- risk exceptions (Confluence)
EXCEPTION_REASONS = [
    "Legacy component scheduled for decommissioning; a WAF rule blocks the attack path until then.",
    "Vendor patch not yet available; the service is only reachable from the internal network.",
    "Fix requires a major framework upgrade planned for next quarter; monitoring alert in place.",
    "Low exposure: the affected endpoint is behind SSO and rate limiting.",
]


def generate_exception_specs(open_findings: list[tuple[str, str]], today: date, seed: int = 11) -> list[dict]:
    """Build risk-exception page specs for some open findings (key, owner_team).

    The mix covers every status the report shows: active, expired, pending and rejected,
    plus two deliberate defects (an unknown finding and a page without an expiry date).
    """
    rng = random.Random(seed)
    picks = rng.sample(open_findings, min(10, len(open_findings)))
    plan = ["Approved+", "Approved+", "Approved+", "Approved+", "Approved-", "Approved-",
            "Pending", "Pending", "Rejected", "Approved+"]
    specs = []
    for (key, team), kind in zip(picks, plan):
        approval = kind.rstrip("+-")
        days = rng.randint(20, 150) if kind != "Approved-" else -rng.randint(5, 40)
        specs.append({"issue_key": key, "owner_team": team or "Platform",
                      "expires_on": (today + timedelta(days=days)).isoformat(), "approval": approval,
                      "approver": "CISO" if approval != "Pending" else "Pending review",
                      "justification": rng.choice(EXCEPTION_REASONS)})
    specs.append({"issue_key": "SEC-9999", "owner_team": "Data", "expires_on": (today + timedelta(days=60)).isoformat(),
                  "approval": "Approved", "approver": "CISO", "justification": EXCEPTION_REASONS[0]})
    if specs:
        specs[-2] = dict(specs[-2], expires_on="")
    return specs


def exception_pages(specs: list[dict]) -> list[dict]:
    """Confluence v2 page objects (as the API returns them) for the given specs."""
    from .exceptions import exception_page_html
    pages = []
    for i, s in enumerate(specs, start=1):
        pages.append({"id": str(900000 + i), "title": f"Risk exception: {s['issue_key']}",
                      "body": {"storage": {"value": exception_page_html(
                          s["issue_key"], s["owner_team"], s["expires_on"], s["approval"], s["approver"],
                          s["justification"])}},
                      "_links": {"webui": f"/spaces/SECEX/pages/{900000 + i}"}})
    return pages


class DemoConfluenceClient:
    """Serves synthetic exception pages for the demo findings."""

    def __init__(self, issues: list[dict] | None = None):
        issues = issues if issues is not None else generate_findings()
        open_ = [(i["key"], (i["fields"].get(FIELD_IDS["Owner Team"]) or {}).get("value"))
                 for i in issues if i["fields"]["status"]["statusCategory"]["name"] != "Done"]
        open_ = list(dict.fromkeys(open_))
        self._pages = exception_pages(generate_exception_specs(open_, date.today()))

    def pages(self, space_key: str, page_size: int = 25):
        yield from self._pages
