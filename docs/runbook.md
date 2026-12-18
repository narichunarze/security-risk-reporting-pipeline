# Operational runbook

## One-time setup
1. **Python 3.11+**: `python -m venv .venv`, activate it, `pip install -r requirements.txt`.
2. **Jira Cloud (free plan)**: create a site and a team-managed space with key `SEC`
   (an existing space key can be changed in Space settings > Details).
3. **Custom fields**: in Space settings > Work types > Task, open *Create a field* and add:
   `Severity` (Dropdown: Critical, High, Medium, Low), `CVSS Score` (Number), `Asset` (Dropdown),
   `Asset Criticality` (Number), `Finding Source` (Dropdown: SAST, DAST, Pentest, Vulnerability Scanner, Bug Bounty),
   `Owner Team` (Dropdown: Payments, Identity, Data, Platform). Save changes.
   For `Asset`, add the option values listed in `src/demo_data.py` (ASSETS).
   Names must match `custom_fields` in `config/settings.json`; the pipeline resolves their ids by name.
4. **Confluence**: on the same site, add Confluence (Free plan) and create a space with key `SECEX`
   (`confluence_space_key` in settings). Exception pages need a Page Properties table with the rows
   Finding, Owner Team, Expires (yyyy-mm-dd), Approval (Approved / Pending / Rejected) and Approver.
   The same API token works for Jira and Confluence.
5. **API token**: Atlassian account > Security > API tokens. Set an expiry date.
6. **Secrets**: copy `.env.example` to `.env` and fill it in, or store the same names in Azure Key Vault
   (`jira-base-url`, `jira-email`, `jira-api-token`) and set only `AZURE_KEY_VAULT_URL` plus the service
   principal variables. Never commit `.env`.
7. **Time zone**: set `jira_user_timezone` in `config/settings.json` to the API user's Atlassian profile
   time zone, because JQL dates are read in that zone.
8. **Seed data** (optional): `python -m src.seed_jira --count 120`, move some work items to In Progress / Done,
   then `python -m src.seed_confluence` to create exception pages for some open findings.

## Daily operation
| Task | Command |
|---|---|
| Incremental run | `python -m src.pipeline` |
| Full reload | `python -m src.pipeline --full` |
| Demo without Jira | `python -m src.pipeline --demo` |
| Tests | `python -m pytest -q` |

Schedule the incremental run with Windows Task Scheduler or cron (for example every 6 hours), then refresh the Power BI dataset.

Each run writes `logs/pipeline.log`, one row in `etl_runs` and one row per check in `dq_results`.

## Troubleshooting
| Symptom | Likely cause | Action |
|---|---|---|
| `Authentication/authorization failed (401)` | Expired or wrong API token, wrong email | Create a new token, update `.env` or Key Vault, rerun. |
| `403` | API user cannot browse the SEC project | Grant Browse Projects to the API user. |
| `HTTP 429 ... retrying` in the log | Jira rate limit | No action; the client waits for `Retry-After`. If it persists, run less often or lower `page_size`. |
| `nextPageToken repeated` / `repeated already-seen issues` warning | Known Jira pagination issue | Data already read is kept. Run `--full` once to confirm the count; check `reconciliation_source_vs_warehouse`. |
| `Custom fields not found in Jira` | A field was renamed or deleted | Restore the field name or update `custom_fields` in settings. |
| `confluence_extraction` FAIL | Confluence not enabled, wrong space key, or the API user cannot view the space | Check `confluence_space_key` and space permissions; the Jira part of the run still completes. |
| `exception_unknown_finding` FAIL | An exception page names a finding key that is not in Jira | Fix the Finding property on the page listed in the check detail. |
| Run status `FAILED_DQ` | A FAIL check in `dq_results` | Open the Data quality page, fix the listed Jira work items at the source, rerun. |
| Reconciliation FAIL | Deleted issues, or missed updates | Run `--full`. Jira's count is approximate, so a 1% gap is tolerated. |

## Recovery
- Reset incremental state: delete `data/state/watermark.json` (next run is a full load).
- Rebuild everything: delete `data/warehouse.db` and run `--full`. Staging is the only stateful table; the star schema is rebuilt every run.

## Security notes
- Use a dedicated read-only Jira account for the pipeline in production.
- Rotate the API token before its expiry; Key Vault keeps the old versions.
- Exports contain internal vulnerability details: store them in a restricted folder and apply RLS in Power BI.
