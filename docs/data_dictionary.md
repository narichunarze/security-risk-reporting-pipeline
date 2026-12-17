# Data dictionary

All tables are produced by `src/warehouse.py` and exported to `data/exports/*.csv`. Dates are UTC.

## fact_finding (grain: one row per security finding / Jira issue)
| Column | Type | Description |
|---|---|---|
| issue_key | text | Jira issue key, e.g. SEC-42. Primary key. |
| summary | text | Finding title. |
| finding_source | text | How it was found: SAST, DAST, Pentest, Vulnerability Scanner, Bug Bounty. |
| cvss_score | number | CVSS base score, 0-10. Out-of-range values are flagged by `cvss_out_of_range`. |
| severity_key / status_key / asset_key / team_key | int | Foreign keys to the dimensions. |
| created_date_key | int (yyyymmdd) | Date the finding was opened. Active relationship to dim_date. |
| resolved_date_key | int (yyyymmdd) | Date it was resolved; blank if open. Inactive relationship to dim_date. |
| sla_due_date_key | int (yyyymmdd) | created date + SLA days for its severity. |
| is_open | 0/1 | 1 unless the Jira status category is Done. |
| days_open | int | Days from creation to resolution, or to today if open. |
| days_overdue | int | Days past the SLA due date (0 if within SLA). |
| sla_breached | 0/1 | 1 if days_overdue > 0. |
| resolution_days | int | Days to resolve; blank if open. Basis for MTTR. |
| Risk Score (DAX column) | number | 0-100 weighted score, see Metric definitions. |
| Risk Band (DAX column) | text | Critical / High / Medium / Low from the thresholds in risk_config. |

## Dimensions
| Table | Columns | Notes |
|---|---|---|
| dim_severity | severity_key, severity, severity_rank (1-4), sla_days | SLA days come from `config/settings.json`. Includes an `Unknown` member for findings without severity. |
| dim_status | status_key, status, status_category | status_category is Jira's To Do / In Progress / Done. |
| dim_asset | asset_key, asset, asset_criticality (1-5) | Criticality comes from the Jira custom field `Asset Criticality`. |
| dim_team | team_key, owner_team, team_lead_email | Lead emails from `config/teams.csv`; used by row-level security. `Unassigned` holds findings without an owner. |
| dim_date | date_key, date, year, month, month_name, year_month, week_of_year | Continuous calendar covering all fact dates up to today. |

## Operational tables
| Table | Description |
|---|---|
| etl_runs | One row per pipeline run: mode (full/incremental), watermarks, rows extracted and upserted, status (SUCCESS / FAILED_DQ). |
| dq_results | One row per check per run: check_name, status (PASS/WARN/FAIL), affected_rows, sample of affected keys. |
| risk_config | Scoring weights and band thresholds (parameter, value, description). |

## Metric definitions
| Metric | Definition |
|---|---|
| Risk Score | 100 x (w_sev x severity_rank/4 + w_cvss x cvss/10 + w_asset x criticality/5 + w_sla x min(1, days_overdue / cap)). Weights must sum to 1. |
| Open Findings | Findings whose status category is not Done. |
| SLA Compliance % | Findings with sla_breached = 0 / all findings in context. |
| MTTR (days) | Average resolution_days, filtered by resolution date. |
| Open Backlog (as of date) | Findings created on or before a date and not resolved by then. |

## Source mapping (Jira Cloud)
| Warehouse column | Jira field |
|---|---|
| severity | custom field `Severity` (select list) |
| cvss_score | custom field `CVSS Score` (number) |
| asset | custom field `Asset` (select list) |
| asset_criticality | custom field `Asset Criticality` (number 1-5) |
| finding_source | custom field `Finding Source` (select list) |
| owner_team | custom field `Owner Team` (select list) |
| status, status_category, created, updated, resolved | standard fields `status`, `created`, `updated`, `resolutiondate` |

Custom field ids differ per Jira site; the pipeline resolves them by display name through `GET /rest/api/3/field`.
