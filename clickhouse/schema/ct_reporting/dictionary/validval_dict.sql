-- object: ct_reporting.validval_dict
-- kind: dictionary

CREATE OR REPLACE DICTIONARY ct_reporting.validval_dict
(
    `tenant_id` UInt16,
    `cpy_cd` String,
    `vvd_type` String,
    `vvd_code` String,
    `description` String DEFAULT '',
    `description_short` String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, vvd_type, vvd_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, trimRight(vvd_type) AS vvd_type, trimRight(vvd_code) AS vvd_code, argMax(description, lower(language_code) LIKE \'%en%\') AS description, argMax(description_short, lower(language_code) LIKE \'%en%\') AS description_short FROM ct_master.v_scct_validvaldsc GROUP BY tenant_id, cpy_cd, vvd_type, vvd_code'))
LIFETIME(MIN 300 MAX 600)
LAYOUT(COMPLEX_KEY_HASHED());
