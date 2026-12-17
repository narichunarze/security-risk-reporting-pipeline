"""Minimal Jira Cloud REST client with retries, pagination and logging.

Search uses POST /rest/api/3/search/jql with nextPageToken pagination (the legacy
/rest/api/3/search endpoint was removed from Jira Cloud). The paginator guards
against a known issue where the API returns a repeated token or never sets isLast.
"""
from __future__ import annotations

import logging
import time
from typing import Iterator

import requests

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}


class JiraApiError(RuntimeError):
    pass


class JiraClient:
    def __init__(self, base_url: str, email: str, api_token: str, *, max_retries: int = 5,
                 timeout: int = 30, session: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.auth = (email, api_token)
        self.session.headers.update({"Accept": "application/json", "Content-Type": "application/json"})

    # ---------------------------------------------------------------- core
    def _request(self, method: str, path: str, **kwargs) -> dict:
        url = f"{self.base_url}{path}"
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:
                wait = min(2 ** attempt, 60)
                log.warning("Network error on %s %s (attempt %d/%d): %s; retrying in %ss",
                            method, path, attempt, self.max_retries, exc, wait)
                time.sleep(wait)
                continue

            if resp.status_code in RETRY_STATUS:
                wait = int(resp.headers.get("Retry-After", min(2 ** attempt, 60)))
                log.warning("HTTP %d on %s %s (attempt %d/%d); retrying in %ss",
                            resp.status_code, method, path, attempt, self.max_retries, wait)
                time.sleep(wait)
                continue
            if resp.status_code in (401, 403):
                raise JiraApiError(f"Authentication/authorization failed ({resp.status_code}) on {path}")
            if not resp.ok:
                raise JiraApiError(f"HTTP {resp.status_code} on {path}: {resp.text[:300]}")
            return resp.json() if resp.content else {}
        raise JiraApiError(f"Gave up on {method} {path} after {self.max_retries} attempts")

    # ------------------------------------------------------------- helpers
    def field_ids_by_name(self) -> dict[str, str]:
        """Map custom field display names (e.g. 'CVSS Score') to ids (customfield_10042)."""
        fields = self._request("GET", "/rest/api/3/field")
        return {f["name"]: f["id"] for f in fields}

    def approximate_count(self, jql: str) -> int:
        data = self._request("POST", "/rest/api/3/search/approximate-count", json={"jql": jql})
        return int(data.get("count", 0))

    def search(self, jql: str, fields: list[str], page_size: int = 100) -> Iterator[dict]:
        """Yield issues for a JQL query, page by page, with loop protection."""
        token: str | None = None
        seen_tokens: set[str] = set()
        seen_ids: set[str] = set()
        page = 0
        while True:
            body = {"jql": jql, "fields": fields, "maxResults": page_size}
            if token:
                body["nextPageToken"] = token
            data = self._request("POST", "/rest/api/3/search/jql", json=body)
            issues = data.get("issues", [])
            page += 1
            new = [i for i in issues if i["id"] not in seen_ids]
            log.info("Page %d: %d issues (%d new)", page, len(issues), len(new))
            if issues and not new:
                log.warning("Page %d repeated already-seen issues; stopping pagination", page)
                return
            for issue in new:
                seen_ids.add(issue["id"])
                yield issue

            token = data.get("nextPageToken")
            if data.get("isLast", True) or not token:
                return
            if token in seen_tokens:
                log.warning("nextPageToken repeated on page %d; stopping pagination", page)
                return
            seen_tokens.add(token)

    def create_issues_bulk(self, issue_updates: list[dict]) -> dict:
        return self._request("POST", "/rest/api/3/issue/bulk", json={"issueUpdates": issue_updates})
