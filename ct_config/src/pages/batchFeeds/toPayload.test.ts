import { describe, expect, it } from 'vitest';
import type { BatchFeedFormValues } from '../../lib/schemas/batchFeed';
import { formToCreatePayload } from './toPayload';

const csvForm: BatchFeedFormValues = {
  name: 'csnx-scwt_ship_hdr',
  description: '',
  source_type: 'csv',
  source_connection_id: 'csv-conn',
  source_schema: 'CSV',
  source_table: 'SCWT_SHIP_HDR',
  source_where: '',
  source_file: 'SCWT_SHIP_HDR.csv',
  source_delimiter: ',',
  source_encoding: 'cp1252',
  source_null_token: '(null)',
  source_business_date_from: 'mtime',
  source_missing_rows: 'keep',
  source_final_state: false,
  destination_type: 'clickhouse',
  target_connection_id: 'ch-conn',
  target_schema: 'ct_master',
  target_table: 'scwt_plan_ship_hdr',
  snowflake_database: '',
  snowflake_warehouse: '',
  clickhouse_database: '',
  load_mode: 'cdc',
  watermark_column: '',
  snapshot_date_column: 'snapshot_date',
  schedule_cron: '',
  enabled: true,
  batch_size: 5000,
  auto_create_target: true,
  keep_history: true,
  retention_months: 36,
  columns: [
    {
      source_column: 'CPY_CD', source_type: null, target_column: 'cpy_cd', target_type: 'text',
      transform: null, nullable: false, is_primary_key: true,
    },
  ],
};

describe('formToCreatePayload source_config', () => {
  it('keeps keys the form does not edit when an existing feed is saved', () => {
    const existing = {
      file: 'OLD.csv',
      converted_from_db2: { schema: 'CSNX', table: 'SCWT_SHIP_HDR' },
      trim_char: true,
      audit: { file: 'SCWA_X.csv' },
    };
    const cfg = formToCreatePayload(csvForm, existing).source_config;
    expect(cfg.file).toBe('SCWT_SHIP_HDR.csv');
    expect(cfg.converted_from_db2).toEqual({ schema: 'CSNX', table: 'SCWT_SHIP_HDR' });
    expect(cfg.trim_char).toBe(true);
    expect(cfg.audit).toEqual({ file: 'SCWA_X.csv' });
  });

  it('writes final_state only when it is switched on', () => {
    expect(formToCreatePayload(csvForm).source_config).not.toHaveProperty('final_state');
    const on = formToCreatePayload({ ...csvForm, source_final_state: true }).source_config;
    expect(on.final_state).toBe(true);
  });

  it('switching final_state off removes a stored value', () => {
    const cfg = formToCreatePayload(csvForm, { final_state: true }).source_config;
    expect(cfg).not.toHaveProperty('final_state');
  });

  it('writes missing_rows only for delete', () => {
    expect(formToCreatePayload(csvForm, { missing_rows: 'delete' }).source_config).not.toHaveProperty('missing_rows');
    const del = formToCreatePayload({ ...csvForm, source_missing_rows: 'delete' }).source_config;
    expect(del.missing_rows).toBe('delete');
  });

  it('a db2 feed keeps its own extra keys too', () => {
    const db2 = { ...csvForm, source_type: 'db2', source_schema: 'CSNX', source_table: 'SCWT_TASK' };
    const cfg = formToCreatePayload(db2, { schema: 'CSNX', table: 'SCWT_TASK', note: 'x' }).source_config;
    expect(cfg).toEqual({ note: 'x', schema: 'CSNX', table: 'SCWT_TASK' });
  });
});
