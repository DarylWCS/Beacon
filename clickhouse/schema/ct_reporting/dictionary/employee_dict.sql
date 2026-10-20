-- object: ct_reporting.employee_dict
-- kind: dictionary
-- source: scripts/clickhouse/reporting/reporting_20_dictionaries.sql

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
