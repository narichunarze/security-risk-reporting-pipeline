# Power BI build guide

## Ready-made project
Open `powerbi/SecurityRiskReport.pbip` instead of building from scratch. It already has the model, measures, RLS roles and the four pages (executive overview, findings detail, risk exceptions, data quality). To switch between real Jira data and the demo data, use Transform data > Edit parameters > `ExportFolder`: `...\data\exports\` (Jira) or `...\data\demo\exports\` (demo, 9 months of history), then Apply changes.

The `.pbix` is built in Power BI Desktop (Windows) from the CSV exports. Follow these steps once; afterwards a refresh picks up every new pipeline run.

## 1. Load the data
1. Run the pipeline (`python -m src.pipeline --demo` or a Jira run) so `data/exports/` has the CSVs.
2. In Power BI Desktop: **Transform data > Manage parameters > New parameter** `ExportFolder` (text) pointing to the `data\exports\` folder, with the trailing backslash.
3. Create the queries from `power_query.m` (one helper function plus one query per table). Close & Apply.

## 2. Model (star schema)
Create these relationships (all single direction, many-to-one from `fact_finding`):

| From (many) | To (one) | Active |
|---|---|---|
| fact_finding[severity_key] | dim_severity[severity_key] | Yes |
| fact_finding[status_key] | dim_status[status_key] | Yes |
| fact_finding[asset_key] | dim_asset[asset_key] | Yes |
| fact_finding[team_key] | dim_team[team_key] | Yes |
| fact_finding[created_date_key] | dim_date[date_key] | Yes |
| fact_finding[resolved_date_key] | dim_date[date_key] | No (used by `USERELATIONSHIP`) |

`risk_config`, `dq_results` and `etl_runs` stay disconnected. Mark `dim_date` as the date table (column `date`). Hide the key columns.

## 3. Measures and scoring
Paste the calculated columns and measures from `measures.dax`. Sort `Risk Band` by `Risk Band Order`. To change the scoring model, edit `config/risk_config.csv`, rerun the pipeline and refresh: no DAX changes needed. The `Risk Config Valid` card flags weights that do not add up to 1.

## 4. Report pages
1. **Executive overview:** cards for Open Findings, Open Critical Risk, SLA Compliance %, MTTR; Open Backlog trend by `dim_date[year_month]`; risk band donut.
2. **Team risk:** matrix of `dim_team[owner_team]` x `Risk Band`; Avg Risk Score (Open) by asset.
3. **SLA:** Open SLA Breaches by severity; table of overdue findings sorted by `days_overdue`.
4. **Data quality:** Last Refresh, Last Run Status, Failed DQ Checks; table of `dq_results` filtered to the latest run.

Accessibility: use the colour-blind-safe theme, keep text contrast at least 4.5:1, add alt text to every visual and set a logical tab order (View > Selection).

## 5. Row-level security
**Modeling > Manage roles**: create `Team Lead` on `dim_team` with `[team_lead_email] = USERPRINCIPALNAME()` and `Security Leadership` with no filter. Test with **View as > Other user** using an email from `config/teams.csv`.

## 6. Publish and operate
- Publish to a workspace (for example *Security Reporting - Dev*). Assign the RLS roles to users or groups in the dataset's Security settings.
- **Scheduled refresh** of local files needs an on-premises data gateway; the simpler path is to write `data/exports` to a OneDrive or SharePoint folder and point `ExportFolder` there.
- **Deployment pipelines** (Dev > Test > Prod) need a Premium, Premium Per User or Fabric capacity workspace; a Fabric trial works for a demo.
