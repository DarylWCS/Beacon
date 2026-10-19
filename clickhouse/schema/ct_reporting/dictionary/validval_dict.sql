-- object: ct_reporting.validval_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- The CSnx code/description lookup used across screens (status codes,
-- flags). language_code is collapsed with anyLast() -- add it to the key if
-- more than one language is ever loaded.
CREATE OR REPLACE DICTIONARY ct_reporting.validval_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    vvd_type                   String,
    vvd_code                   String,
    description                String DEFAULT '',
    description_short          String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, vvd_type, vvd_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, vvd_type, vvd_code, anyLast(description) AS description, anyLast(description_short) AS description_short FROM ct_master.v_scct_validvaldsc GROUP BY tenant_id, cpy_cd, vvd_type, vvd_code'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);
