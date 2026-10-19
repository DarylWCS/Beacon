-- object: ct_reporting.vendor_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

-- Vendor attributes. NOTE: no vendor name column exists in SCWT_VENDOR;
-- vendor_manfacturer is the closest label. Confirm with CSnx.
CREATE OR REPLACE DICTIONARY ct_reporting.vendor_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    facl                       String,
    whse                       String,
    vendor_code                String,
    buyer_code                 String DEFAULT '',
    vendor_manfacturer         String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, facl, whse, vendor_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, facl, whse, vendor_code, buyer_code, vendor_manfacturer FROM ct_master.v_vendor'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);
