// =====================================================================
// Power Query (M) for the CSV exports in data/exports
// 1. Home > Transform data > Manage Parameters > New:
//      Name: ExportFolder   Type: Text   Value: C:\...\security-risk-reporting-pipeline\data\exports\
// 2. Create the helper function below as a blank query named fnLoadCsv.
// 3. Create one blank query per table, e.g.  = fnLoadCsv("fact_finding", FactTypes)
// =====================================================================

// ---- fnLoadCsv ------------------------------------------------------
(tableName as text, columnTypes as list) as table =>
let
    Source   = Csv.Document(
                   File.Contents(ExportFolder & tableName & ".csv"),
                   [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    // Empty strings from the CSV become nulls before typing
    Cleaned  = Table.ReplaceValue(Promoted, "", null, Replacer.ReplaceValue, Table.ColumnNames(Promoted)),
    Typed    = Table.TransformColumnTypes(Cleaned, columnTypes, "en-US")
in
    Typed

// ---- fact_finding -------------------------------------------------
let
    FactTypes = {
        {"issue_key", type text}, {"summary", type text}, {"finding_source", type text},
        {"cvss_score", type number}, {"severity_key", Int64.Type}, {"status_key", Int64.Type},
        {"asset_key", Int64.Type}, {"team_key", Int64.Type}, {"created_date_key", Int64.Type},
        {"resolved_date_key", Int64.Type}, {"sla_due_date_key", Int64.Type}, {"is_open", Int64.Type},
        {"days_open", Int64.Type}, {"days_overdue", Int64.Type}, {"sla_breached", Int64.Type},
        {"resolution_days", Int64.Type}
    },
    Result = fnLoadCsv("fact_finding", FactTypes)
in
    Result

// ---- dim_date ---------------------------------------------------------
let
    Result = fnLoadCsv("dim_date", {
        {"date_key", Int64.Type}, {"date", type date}, {"year", Int64.Type}, {"month", Int64.Type},
        {"month_name", type text}, {"year_month", type text}, {"week_of_year", Int64.Type}})
in
    Result

// ---- dim_severity / dim_status / dim_asset / dim_team -------------------
// = fnLoadCsv("dim_severity", {{"severity_key", Int64.Type}, {"severity", type text}, {"severity_rank", Int64.Type}, {"sla_days", Int64.Type}})
// = fnLoadCsv("dim_status",   {{"status_key", Int64.Type}, {"status", type text}, {"status_category", type text}})
// = fnLoadCsv("dim_asset",    {{"asset_key", Int64.Type}, {"asset", type text}, {"asset_criticality", Int64.Type}})
// = fnLoadCsv("dim_team",     {{"team_key", Int64.Type}, {"owner_team", type text}, {"team_lead_email", type text}})

// ---- operational tables --------------------------------------------------
// = fnLoadCsv("dq_results",  {{"run_id", type text}, {"check_name", type text}, {"status", type text}, {"affected_rows", Int64.Type}, {"detail", type text}})
// = fnLoadCsv("etl_runs",    {{"run_id", type text}, {"mode", type text}, {"started_at", type datetimezone}, {"finished_at", type datetimezone}, {"watermark_from", type text}, {"watermark_to", type text}, {"extracted", Int64.Type}, {"upserted", Int64.Type}, {"status", type text}})
// = fnLoadCsv("risk_config", {{"parameter", type text}, {"value", type number}, {"description", type text}})
