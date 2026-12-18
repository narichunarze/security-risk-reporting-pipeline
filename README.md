# Security Risk Reporting Pipeline

Automated reporting for security findings tracked in Jira Cloud and risk exceptions documented in Confluence Cloud: a Python pipeline extracts findings incrementally through the Jira REST API, reads exception pages and their page properties through the Confluence REST API, runs data quality and reconciliation checks, loads a star schema, and feeds a Power BI report with a configurable DAX risk-scoring model and row-level security.

All data in this repository is fictitious.

![Executive overview page of the Power BI report (demo data)](docs/screenshots/executive_overview.png)

![Risk exceptions page: exceptions read from Confluence page properties (demo data)](docs/screenshots/risk_exceptions.png)

## What it does
- **Extracts** findings with JQL through `POST /rest/api/3/search/jql`, following `nextPageToken` pagination, with retries, exponential backoff, `Retry-After` handling, a guard against pagination loops, and structured logging.
- **Loads incrementally** using an `updated` watermark with an overlap window and idempotent upserts.
- **Reads risk exceptions from Confluence** with the v2 API (cursor pagination): each exception page holds a Page Properties table (finding, owner team, expiry, approval, approver), so accepted risk is reported apart from open risk, and expired or pending exceptions are flagged.
- **Resolves Jira custom fields** (Severity, CVSS Score, Asset, Asset Criticality, Finding Source, Owner Team) by name, so it works on any Jira site.
- **Checks data quality** every run: duplicates, missing required fields, out-of-range CVSS, impossible dates, reconciliation of warehouse counts against the source, and exception pages that are incomplete, have an invalid approval or point to a finding that does not exist.
- **Models** a star schema (`fact_finding` plus severity, status, asset, team and date dimensions) and exports it for Power BI.
- **Scores risk** in DAX from severity, CVSS, asset criticality and SLA overdue days, with weights and thresholds kept in `config/risk_config.csv`.
- **Secures** access with row-level security by team and keeps credentials in environment variables or Azure Key Vault.

## Quick start (no Jira account needed)
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m src.pipeline --demo      # full load of 240 synthetic findings
python -m src.pipeline --demo      # second run is incremental
python -m pytest -q
```
Outputs: `data/demo/exports/*.csv` and `data/demo/warehouse.db` (kept apart from real Jira data in `data/exports/`), plus `logs/pipeline.log`. The demo data contains planted defects (a duplicate, missing fields, an invalid CVSS) so the data quality checks have something to report.

## Run against Jira Cloud
Follow [docs/runbook.md](docs/runbook.md): create the SEC project and custom fields, add an API token to `.env` (or Azure Key Vault), optionally seed it with `python -m src.seed_jira` and `python -m src.seed_confluence`, then run `python -m src.pipeline`.

## Power BI
Open the ready-made Power BI project `powerbi/SecurityRiskReport.pbip` (semantic model in TMDL, report in PBIR), or build it step by step with [powerbi/BUILD_GUIDE.md](powerbi/BUILD_GUIDE.md), using [power_query.m](powerbi/power_query.m) and [measures.dax](powerbi/measures.dax). Pages: executive overview, findings detail, risk exceptions and data quality.

## Documentation
- [Technical design](docs/technical_design.md): architecture and design decisions
- [Data dictionary](docs/data_dictionary.md): tables, columns and metric definitions
- [Runbook](docs/runbook.md): setup, scheduling, troubleshooting and recovery

## Repository layout
```
src/          pipeline, Jira client, quality checks, warehouse, demo data, seeding
config/       settings, risk scoring config, team leads for RLS
powerbi/      Power Query (M), DAX measures, build guide
docs/         design, data dictionary, runbook
tests/        pytest suite (pagination, retries, incremental load, data quality)
```

## Tech
Python, Jira Cloud REST API, JQL, Confluence Cloud REST API v2, SQLite, SQL, Power BI, DAX, Power Query (M), Azure Key Vault, GitHub Actions.
