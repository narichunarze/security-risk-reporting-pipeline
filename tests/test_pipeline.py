import shutil
import sqlite3
from pathlib import Path

import pytest

from src import pipeline, quality
from src.demo_data import DemoJiraClient, generate_findings
from src.jira_client import JiraClient

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def workdir(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    return tmp_path


class FakeResponse:
    def __init__(self, payload, status=200, headers=None):
        self._payload, self.status_code, self.headers = payload, status, headers or {}
        self.ok = status < 400
        self.content = b"x"
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers, self.auth, self.calls = {}, None, []

    def request(self, method, url, **kwargs):
        self.calls.append(kwargs.get("json"))
        return self.responses.pop(0)


def _issue(i):
    return {"id": str(i), "key": f"SEC-{i}", "fields": {}}


def test_pagination_follows_next_page_token():
    session = FakeSession([
        FakeResponse({"issues": [_issue(1), _issue(2)], "nextPageToken": "t1", "isLast": False}),
        FakeResponse({"issues": [_issue(3)], "isLast": True}),
    ])
    client = JiraClient("https://x.atlassian.net", "a@b.c", "tok", session=session)
    keys = [i["key"] for i in client.search("project = SEC", ["summary"])]
    assert keys == ["SEC-1", "SEC-2", "SEC-3"]
    assert session.calls[1]["nextPageToken"] == "t1"


def test_pagination_stops_on_repeated_page():
    page = {"issues": [_issue(1)], "nextPageToken": "same", "isLast": False}
    session = FakeSession([FakeResponse(page)] * 5)
    client = JiraClient("https://x.atlassian.net", "a@b.c", "tok", session=session)
    assert len(list(client.search("project = SEC", ["summary"]))) == 1
    assert len(session.calls) == 2


def test_retry_on_rate_limit(monkeypatch):
    monkeypatch.setattr("src.jira_client.time.sleep", lambda s: None)
    session = FakeSession([FakeResponse({}, 429, {"Retry-After": "1"}), FakeResponse({"count": 7})])
    client = JiraClient("https://x.atlassian.net", "a@b.c", "tok", session=session)
    assert client.approximate_count("project = SEC") == 7


def test_full_then_incremental_run(workdir):
    client = DemoJiraClient(generate_findings(60))
    first = pipeline.run(client=client, root=workdir)
    assert first["mode"] == "full" and first["upserted"] == 60
    second = pipeline.run(client=client, root=workdir)
    assert second["mode"] == "incremental"
    assert second["extracted"] < first["extracted"]
    conn = sqlite3.connect(workdir / "data" / "warehouse.db")
    assert conn.execute("SELECT COUNT(*) FROM fact_finding").fetchone()[0] == 60
    assert (workdir / "data" / "exports" / "fact_finding.csv").exists()


def test_quality_checks_flag_defects():
    from src.transform import normalize_issue
    from src.demo_data import FIELD_IDS
    import json
    custom = json.loads((ROOT / "config" / "settings.json").read_text())["custom_fields"]
    records = [normalize_issue(i, FIELD_IDS, custom) for i in generate_findings(60)]
    deduped, results = quality.check_batch(records)
    status = {name: s for name, s, _, _ in results}
    assert len(deduped) == 60
    assert status["duplicate_issue_keys_in_batch"] == "WARN"
    assert status["missing_severity"] == "FAIL"
    assert status["cvss_out_of_range"] == "FAIL"


def test_page_properties_are_parsed():
    from src.exceptions import exception_page_html, parse_page_properties
    html = exception_page_html("SEC-7", "Payments", "2027-01-31", "Approved", "CISO", "Reason")
    props = parse_page_properties(html)
    assert props["Finding"] == "SEC-7" and props["Expires"] == "2027-01-31" and props["Approval"] == "Approved"


def test_confluence_pagination_follows_cursor():
    from src.confluence_client import ConfluenceClient
    session = FakeSession([
        FakeResponse({"results": [{"id": "1"}]}),  # space lookup
        FakeResponse({"results": [{"id": "10"}, {"id": "11"}], "_links": {"next": "/wiki/api/v2/spaces/1/pages?cursor=abc"}}),
        FakeResponse({"results": [{"id": "12"}], "_links": {}}),
    ])
    client = ConfluenceClient("https://x.atlassian.net", "a@b.c", "tok", session=session)
    assert [p["id"] for p in client.pages("SECEX")] == ["10", "11", "12"]


def test_exception_status_rules():
    from datetime import date
    from src.exceptions import exception_status
    today = date(2026, 12, 17)
    assert exception_status({"approval": "Approved", "expires_on": "2027-01-01"}, today) == "Active"
    assert exception_status({"approval": "Approved", "expires_on": "2026-12-01"}, today) == "Expired"
    assert exception_status({"approval": "Pending", "expires_on": "2027-01-01"}, today) == "Pending"
    assert exception_status({"approval": "Rejected", "expires_on": "2027-01-01"}, today) == "Rejected"
    assert exception_status({"approval": "Approved", "expires_on": None}, today) == "Incomplete"


def test_demo_run_loads_exceptions_and_flags_defects(workdir):
    from src.demo_data import DemoConfluenceClient
    issues = generate_findings(60)
    result = pipeline.run(client=DemoJiraClient(issues), confluence_client=DemoConfluenceClient(issues), root=workdir)
    assert result["exceptions"] == 11
    conn = sqlite3.connect(workdir / "data" / "warehouse.db")
    statuses = {s for (s,) in conn.execute("SELECT DISTINCT exception_status FROM fact_exception")}
    assert {"Active", "Expired", "Pending", "Rejected"} <= statuses
    dq = dict(conn.execute("SELECT check_name, status FROM dq_results"))
    assert dq["exception_unknown_finding"] == "FAIL" and dq["exception_missing_properties"] == "FAIL"
    assert (workdir / "data" / "exports" / "fact_exception.csv").exists()
