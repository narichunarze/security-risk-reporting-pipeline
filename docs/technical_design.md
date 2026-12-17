# Technical design

## Goal
Give security leadership and team leads one trusted view of open security findings: how many, how risky, who owns them and whether remediation SLAs are met, with automated refresh and visible data quality.

## Architecture
```
Jira Cloud (SEC project)
   │  POST /rest/api/3/search/jql  (JQL, nextPageToken, custom fields)
   ▼
Extract (src/jira_client.py) ── retries, backoff, Retry-After, loop guard, logging
   ▼
Normalize (src/transform.py) ── custom field ids resolved by name
   ▼
Quality checks (src/quality.py) ── duplicates, missing fields, ranges, dates
   ▼
Staging upsert (SQLite stg_findings) ── idempotent, keyed on issue_key
   ▼
Star schema rebuild (src/warehouse.py) + reconciliation vs source count
   ▼
CSV exports ──► Power BI (Power Query, DAX risk scoring, RLS)
```

## Key decisions
| Decision | Why |
|---|---|
| Incremental extraction on `updated`, with a watermark and a 10-minute overlap | Reads only changed findings; the overlap covers edits made during the previous run, and upserts make reprocessing harmless. |
| Upsert only if the incoming `updated_at` is newer or equal | Out-of-order pages can never overwrite newer data with older data. |
| Star schema rebuilt from staging every run | At this scale it takes milliseconds and guarantees dimensions and facts are always consistent. For millions of rows, switch to incremental fact merges. |
| Pagination guard (repeated token or repeated issue ids stops the loop) | The Jira search endpoint has known cases of never returning `isLast`; without a guard the job could loop forever. |
| Reconciliation against `/search/approximate-count` with 1% tolerance | Detects missed or deleted findings; tolerance because the count is approximate. |
| Data quality failures recorded, not fatal | Leaders still get a refreshed report, and the failed checks are visible on the Data quality page with the affected keys. |
| Risk scoring in DAX driven by `risk_config.csv` | Weights and thresholds can be tuned by the security team without editing the model. |
| Secrets from environment or Azure Key Vault (`DefaultAzureCredential`) | No secrets in code or config; works with a Microsoft Entra ID service principal in production. |

## Extending
- **Confluence**: pull policy exception pages with `GET /wiki/api/v2/pages` and page properties, join on issue key.
- **Microsoft Graph**: pull group memberships (`/groups/{id}/members`) to automate quarterly access-review evidence.
- **Scanners**: add an extractor per tool (for example ZAP or Semgrep JSON output) that writes to the same staging schema.
- **Fabric**: replace SQLite with a Lakehouse table and schedule the notebook in Data Factory.
