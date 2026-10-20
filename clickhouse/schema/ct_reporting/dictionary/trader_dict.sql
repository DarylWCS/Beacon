-- object: ct_reporting.trader_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- Trader names -- the delivery-point naming the customer table lacks.
CREATE OR REPLACE DICTIONARY ct_reporting.trader_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    facl                       String,
    whse                       String,
    trader_code                String,
    trader_type                String,
    trader_name                String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, facl, whse, trader_code, trader_type
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, facl, whse, trader_code, trader_type, trader_name FROM ct_master.v_trader'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);
