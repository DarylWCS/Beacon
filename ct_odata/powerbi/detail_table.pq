// Control Tower OData -- a fact or detail table (dv_task, rv_..., ...) with incremental refresh.
// Fact and detail tables must be read a date window at a time (at most the client's
// "max date window", 92 days unless changed), filtered on the table's date column
// (ct-config -> OData Views lists it). This query filters with RangeStart / RangeEnd,
// which Power BI's incremental refresh sets for each partition; the filter folds into
// the OData $filter, so ClickHouse reads only that window.
//
// 1. Manage Parameters -> New: RangeStart and RangeEnd, type Date/Time, any current values
//    (e.g. 01/09/2026 and 01/10/2026).
// 2. Blank Query -> Advanced Editor, paste, set the three values below.
// 3. Table -> Incremental refresh: archive what you need, refresh a window of at most the
//    client's max window (e.g. "refresh 1 month"), so each partition is within the limit.
let
    ServiceUrl = "https://localhost/odata/v1",
    Table      = "dv_task",
    DateColumn = "created_date",                 // the table's window column (OData Views)

    Source   = OData.Feed(ServiceUrl, null, [Implementation = "2.0"]),
    Rows     = Source{[Name = Table, Signature = "table"]}[Data],
    // For an Edm.Date column compare with Date.From(...); for a date-time column use the
    // DateTimeZone values directly: DateTimeZone.From(RangeStart).
    Windowed = Table.SelectRows(Rows, each
                   Record.Field(_, DateColumn) >= Date.From(RangeStart)
               and Record.Field(_, DateColumn) <  Date.From(RangeEnd))
in
    Windowed
