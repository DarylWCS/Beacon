-- object: ct_reporting.customer_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- Customer (store) attributes. NOTE: SCWT_CUSTOMER carries no store name
-- and no channel column -- names appear to live on the trader table, and the
-- Clicks/Medical channel source is still an open assumption (spec 16).
CREATE OR REPLACE DICTIONARY ct_reporting.customer_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    facl                       String,
    whse                       String,
    customer_code              String,
    customer_status            String DEFAULT '',
    customer_type              String DEFAULT '',
    cust_profile               String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, facl, whse, customer_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, facl, whse, customer_code, customer_status, customer_type, cust_profile FROM ct_master.v_scwt_customer'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);
