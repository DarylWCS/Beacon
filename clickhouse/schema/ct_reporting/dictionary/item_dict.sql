-- object: ct_reporting.item_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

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
