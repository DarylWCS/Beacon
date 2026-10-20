-- object: ct_reporting.task_type_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- Task type descriptions. Keyed per site -- CSnx defines task types
-- per facility/warehouse.
CREATE OR REPLACE DICTIONARY ct_reporting.task_type_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    facl                       String,
    whse                       String,
    task_type                  String,
    task_desc                  String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, facl, whse, task_type
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, facl, whse, task_type, anyLast(task_desc) AS task_desc FROM ct_master.v_scwt_task_type GROUP BY tenant_id, cpy_cd, facl, whse, task_type'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);
