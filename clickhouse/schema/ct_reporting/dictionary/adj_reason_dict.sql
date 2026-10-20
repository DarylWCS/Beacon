-- object: ct_reporting.adj_reason_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- Adjustment reason descriptions.
CREATE OR REPLACE DICTIONARY ct_reporting.adj_reason_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    adj_reason_code            String,
    adj_reason_desc            String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, adj_reason_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, adj_reason_code, anyLast(adj_reason_desc) AS adj_reason_desc FROM ct_master.v_scwt_adj_reason GROUP BY tenant_id, cpy_cd, adj_reason_code'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);
