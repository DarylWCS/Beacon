-- DESIGN OF RECORD (2026-10-19): the objects in this file are also in clickhouse/schema/,
-- one file per object, which the schema manager (ct-config -> Schema) checks every server
-- against. Change both until the numbered steps become wrappers (schema manager plan, Phase 4).

-- ============================================================================
-- Control Tower for Clicks -- dictionaries, v2
--
-- Supersedes 20_dictionaries.sql (2026-08-20). Two changes.
--
-- 1. Every source query now reads ct_master.v_<table> instead of
--    ct_master.<table>, and FINAL is gone. Under the CDC feed model the old
--    table names no longer exist: each captured table is stored as
--    <table>_raw plus <table>_current, and ct_replica_writer creates
--    ct_master.v_<table> over the current table, applying FINAL and hiding
--    deleted rows. One layer decides how "current" is resolved, and it is not
--    this file.
--
-- 2. tenant_id is UInt16, not UInt8. ct_replica_writer declares the column as
--    `UInt16 DEFAULT 1` (ct_replica_writer/schema.py, TENANT_DDL). The old file
--    said UInt8, so the dictionary key type did not match the column being
--    passed to it by the curated views. Fixed here.
--
-- The GROUP BY / anyLast() wrappers are kept exactly as they were. They are not
-- there to deduplicate CDC rows -- v_ has already done that -- but because
-- several dictionary keys are shorter than the source table's primary key. The
-- item description, for example, is keyed without facility and warehouse, so
-- the per-site rows still have to be collapsed.
--
-- Refresh is every 300-600 seconds, so a label change appears within ten
-- minutes.
--
-- Usage from a view:  dictGet('ct_reporting.item_dict', 'item_desc',
--                             tuple(tenant_id, cpy_cd, item_owner, item_code))
-- ============================================================================


-- Item labels. Keyed WITHOUT facility/warehouse: the description of an item
-- does not vary by site, so anyLast() collapses the per-site rows. If a
-- site-specific attribute is ever needed, that is a second dictionary.
CREATE OR REPLACE DICTIONARY ct_reporting.item_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    item_owner                 String,
    item_code                  String,
    item_desc                  String DEFAULT '',
    item_size                  String DEFAULT '',
    commodity                  Int32 DEFAULT 0,
    sub_comm                   Int32 DEFAULT 0,
    fam_group                  Int32 DEFAULT 0,
    item_stat                  String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, item_owner, item_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, item_owner, item_code, anyLast(item_desc) AS item_desc, anyLast(item_size) AS item_size, anyLast(commodity) AS commodity, anyLast(sub_comm) AS sub_comm, anyLast(fam_group) AS fam_group, anyLast(item_stat) AS item_stat FROM ct_master.v_item_master GROUP BY tenant_id, cpy_cd, item_owner, item_code'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);

-- Location labels -- type, aisle, section, slot class. Keyed on the trimmed code:
-- warehouse 02's location codes are stored padded to 14 characters (warehouse 01's are
-- not), and a lookup with a trimmed pallet location must find them (pallet spec D15).
CREATE OR REPLACE DICTIONARY ct_reporting.location_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    loc_facl                   String,
    loc_whse                   String,
    location                   String,
    location_type              String DEFAULT '',
    aisle                      String DEFAULT '',
    whse_sect                  String DEFAULT '',
    slot_type                  String DEFAULT '',
    access_area                String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, loc_facl, loc_whse, location
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, loc_facl, loc_whse, trimRight(location) AS location, location_type, aisle, whse_sect, slot_type, access_area FROM ct_master.v_location'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);

-- Operator labels. scwt_employee is one row per employee (the slim
-- employee table is one row per employee per site).
CREATE OR REPLACE DICTIONARY ct_reporting.employee_dict
(
    tenant_id                  UInt16,
    cpy_cd                     String,
    employee_code              String,
    employee_name              String DEFAULT '',
    supervisor_code            String DEFAULT '',
    emp_dept                   String DEFAULT '',
    curr_shift                 String DEFAULT ''
)
PRIMARY KEY tenant_id, cpy_cd, employee_code
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, cpy_cd, employee_code, anyLast(employee_name) AS employee_name, anyLast(supervisor_code) AS supervisor_code, anyLast(emp_dept) AS emp_dept, anyLast(curr_shift) AS curr_shift FROM ct_master.v_scwt_employee GROUP BY tenant_id, cpy_cd, employee_code'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 300 MAX 600);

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

-- Operating parameters (ct-config Parameters, ct_plan.parameter_values): the value in
-- force today per tenant, facility, carrier and key. The status views in step 40 look a
-- parameter up for the row's facility, then for every facility ('' ), so a facility
-- value overrides the tenant-wide one. Reads ct_plan directly: dv_parameter is step 40.
-- A missing key is NULL (dictGetOrNull), never 0. AI question card plan 2.1.
CREATE OR REPLACE DICTIONARY ct_reporting.param_dict
(
    tenant_id      UInt16,
    facility_code  String,
    carrier_code   String,
    key            String,
    value_num      Float64,
    value          String DEFAULT ''
)
PRIMARY KEY tenant_id, facility_code, carrier_code, key
SOURCE(CLICKHOUSE(QUERY 'SELECT tenant_id, facility_code, carrier_code, key, argMax(n, eff) AS value_num, argMax(v, eff) AS value FROM (SELECT tenant_id, facility_code, carrier_code, key, value AS v, value_num AS n, effective_from AS eff FROM ct_plan.parameter_values FINAL WHERE is_deleted = 0 AND effective_from <= today()) GROUP BY tenant_id, facility_code, carrier_code, key'))
LAYOUT(COMPLEX_KEY_HASHED())
LIFETIME(MIN 60 MAX 120);
