"""Confluence Cloud REST API v2 client: spaces and pages with cursor pagination.

Reuses the Jira client's session, retry and logging behaviour: both products sit on
the same Atlassian site and accept the same API token.
"""
from __future__ import annotations

import logging
from typing import Iterator

from .jira_client import JiraApiError, JiraClient

log = logging.getLogger(__name__)


class ConfluenceClient(JiraClient):
    def space_id(self, space_key: str) -> str:
        data = self._request("GET", f"/wiki/api/v2/spaces?keys={space_key}")
        results = data.get("results", [])
        if not results:
            raise JiraApiError(f"Confluence space '{space_key}' not found")
        return results[0]["id"]

    def pages(self, space_key: str, page_size: int = 25) -> Iterator[dict]:
        """Yield current pages of a space with their storage-format body.

        Pagination follows the cursor in `_links.next`, as the v2 API returns it.
        """
        sid = self.space_id(space_key)
        path = f"/wiki/api/v2/spaces/{sid}/pages?limit={page_size}&body-format=storage&status=current"
        seen: set[str] = set()
        page = 0
        while path:
            data = self._request("GET", path)
            results = data.get("results", [])
            page += 1
            log.info("Confluence page %d: %d pages", page, len(results))
            for item in results:
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                yield item
            nxt = (data.get("_links") or {}).get("next")
            if nxt and nxt == path:
                log.warning("Confluence cursor repeated; stopping pagination")
                return
            path = nxt

    def create_page(self, space_id: str, title: str, storage_html: str) -> dict:
        body = {"spaceId": space_id, "status": "current", "title": title,
                "body": {"representation": "storage", "value": storage_html}}
        return self._request("POST", "/wiki/api/v2/pages", json=body)
