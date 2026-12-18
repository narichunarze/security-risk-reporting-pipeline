"""Risk exceptions documented as Confluence pages with a Page Properties table.

Each exception page holds a "Page Properties" (details) macro, for example:

    | Finding     | SEC-42      |
    | Owner Team  | Payments    |
    | Expires     | 2027-03-31  |
    | Approval    | Approved    |
    | Approver    | CISO        |

This module parses those properties and turns each page into a flat record.
"""
from __future__ import annotations

import re
from datetime import date
from html import unescape
from html.parser import HTMLParser

APPROVALS = {"Approved", "Pending", "Rejected"}


class _PropertiesParser(HTMLParser):
    """Collect <th>/<td> pairs inside the first `details` structured macro."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0          # >0 while inside the details macro
        self.done = False
        self.cell: str | None = None
        self.buffer: list[str] = []
        self.row: list[str] = []
        self.props: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "ac:structured-macro":
            if self.depth:
                self.depth += 1
            elif not self.done and a.get("ac:name") == "details":
                self.depth = 1
        elif self.depth and tag in ("th", "td"):
            self.cell, self.buffer = tag, []
        elif self.depth and tag == "tr":
            self.row = []

    def handle_endtag(self, tag):
        if tag == "ac:structured-macro" and self.depth:
            self.depth -= 1
            if self.depth == 0:
                self.done = True
        elif self.depth and tag in ("th", "td") and self.cell:
            self.row.append(re.sub(r"\s+", " ", "".join(self.buffer)).strip())
            self.cell = None
        elif self.depth and tag == "tr" and len(self.row) >= 2:
            self.props[self.row[0]] = self.row[1]

    def handle_data(self, data):
        if self.cell:
            self.buffer.append(data)


def parse_page_properties(storage_html: str) -> dict[str, str]:
    parser = _PropertiesParser()
    parser.feed(storage_html or "")
    return {k: unescape(v) for k, v in parser.props.items()}


def normalize_exception(page: dict, mapping: dict[str, str], base_url: str = "") -> dict | None:
    """Return a flat exception record, or None if the page has no properties table."""
    body = ((page.get("body") or {}).get("storage") or {}).get("value", "")
    props = parse_page_properties(body)
    if not props:
        return None
    get = lambda logical: (props.get(mapping[logical]) or "").strip() or None
    expires = get("expires_on")
    if expires and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
        expires = None
    approval = get("approval")
    webui = ((page.get("_links") or {}).get("webui")) or ""
    return {
        "page_id": str(page["id"]),
        "title": page.get("title"),
        "issue_key": (get("issue_key") or "").upper() or None,
        "owner_team": get("owner_team"),
        "expires_on": expires,
        "approval": approval,
        "approver": get("approver"),
        "page_url": f"{base_url.rstrip('/')}/wiki{webui}" if webui else None,
    }


def exception_status(record: dict, as_of: date) -> str:
    approval = record.get("approval")
    if approval == "Rejected":
        return "Rejected"
    if approval != "Approved":
        return "Pending"
    if not record.get("expires_on"):
        return "Incomplete"  # approved but without an expiry date: not counted as accepted risk
    if date.fromisoformat(record["expires_on"]) < as_of:
        return "Expired"
    return "Active"


def exception_page_html(issue_key: str, owner_team: str, expires_on: str, approval: str,
                        approver: str, justification: str) -> str:
    """Storage-format body for a new exception page (used to seed Confluence)."""
    rows = [("Finding", issue_key), ("Owner Team", owner_team), ("Expires", expires_on),
            ("Approval", approval), ("Approver", approver)]
    table = "".join(f"<tr><th><p>{k}</p></th><td><p>{v}</p></td></tr>" for k, v in rows)
    return ('<ac:structured-macro ac:name="details" ac:schema-version="1"><ac:rich-text-body>'
            f"<table><tbody>{table}</tbody></table></ac:rich-text-body></ac:structured-macro>"
            f"<h2>Justification</h2><p>{justification}</p>"
            "<h2>Compensating controls</h2><p>Documented by the owner team and reviewed by Security.</p>")
