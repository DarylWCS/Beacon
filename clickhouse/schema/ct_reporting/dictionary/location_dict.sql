-- object: ct_reporting.location_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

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
