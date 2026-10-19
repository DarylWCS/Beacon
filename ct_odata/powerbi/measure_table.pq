// Control Tower OData -- a measure table (kv_<measure>) in Import mode.
// Get Data -> Blank Query -> Advanced Editor, paste, set the two values below.
// Sign in when asked: Basic, user name = the API client's name, password = its API key.
let
    ServiceUrl = "https://localhost/odata/v1",          // ct-config -> API Clients shows yours
    Measure    = "kv_your_measure",                      // a kv_ table from the navigator

    Source = OData.Feed(ServiceUrl, null, [Implementation = "2.0"]),
    kv     = Source{[Name = Measure, Signature = "table"]}[Data],
    // bucket is the warehouse's local wall-clock sent with a Z; drop the zone so it shows
    // the same hours as the DirectQuery (ClickHouseWCS) path. bucket_date needs nothing.
    local  = Table.TransformColumns(kv, {{"bucket", DateTimeZone.RemoveZone, type datetime}})
in
    local
