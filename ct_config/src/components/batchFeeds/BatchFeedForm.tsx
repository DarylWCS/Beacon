import { useForm, useFieldArray, Controller, type FieldErrors } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { Plus, X, Wand2 } from 'lucide-react';
import { batchFeedSchema, type BatchFeedFormValues } from '../../lib/schemas/batchFeed';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { useDiscoverColumnsByConnection } from '../../hooks/useBatchFeeds';
import { useConnections } from '../../hooks/useConnections';
import { useNotificationStore } from '../../store/notifications';
import type { BatchFeed } from '../../types/batchFeed';

interface BatchFeedFormProps {
  defaultValues?: BatchFeed;
  isEditing?: boolean;
  onSubmit: (data: BatchFeedFormValues) => void;
  loading?: boolean;
}

const SOURCE_TYPES = [
  { value: 'db2', label: 'DB2' },
  { value: 'csv', label: 'CSV snapshots' },
];

const DESTINATION_TYPES = [
  { value: 'postgres', label: 'Postgres (ct_data)' },
  { value: 'snowflake', label: 'Snowflake' },
  { value: 'clickhouse', label: 'ClickHouse' },
];

const LOAD_MODES: { value: 'full_refresh' | 'incremental' | 'snapshot_append' | 'cdc'; label: string; hint: string; allowedTargets?: ('postgres' | 'snowflake' | 'clickhouse')[] }[] = [
  { value: 'full_refresh', label: 'Full refresh', hint: 'Truncate target and reload everything each run.' },
  { value: 'incremental', label: 'Incremental', hint: 'Upsert rows where watermark > last seen value.' },
  { value: 'snapshot_append', label: 'Snapshot append', hint: 'Append a daily snapshot — keeps full history per date.', allowedTargets: ['snowflake', 'clickhouse'] },
  { value: 'cdc', label: 'CDC replication', hint: 'Replicate a table into ClickHouse as current state plus history. Fed by the DB2 log (SQL Replication) or by daily CSV snapshots, depending on the source. No schedule.', allowedTargets: ['clickhouse'] },
];

const TARGET_TYPE_PRESETS = ['text', 'integer', 'bigint', 'numeric(18,4)', 'boolean', 'timestamptz', 'date'];

function flattenErrors(node: unknown, prefix = ''): { path: string; message: string }[] {
  if (!node || typeof node !== 'object') return [];
  const obj = node as Record<string, unknown>;
  if (typeof obj.type === 'string' && typeof obj.message === 'string') {
    return [{ path: prefix.replace(/\.$/, '') || '(form)', message: obj.message }];
  }
  const out: { path: string; message: string }[] = [];
  for (const key of Object.keys(obj)) {
    const child = obj[key];
    if (child === undefined) continue;
    out.push(...flattenErrors(child, prefix ? `${prefix}${key}.` : `${key}.`));
  }
  return out;
}

export function BatchFeedForm({ defaultValues, isEditing, onSubmit, loading }: BatchFeedFormProps) {
  const addNotification = useNotificationStore((s) => s.addNotification);
  const discover = useDiscoverColumnsByConnection();
  const { data: connections = [] } = useConnections();
  const sourceConns = connections.filter((c) => ['db2', 'csv'].includes(c.conn_type));
  const targetConns = connections.filter((c) => ['postgres', 'snowflake', 'clickhouse'].includes(c.conn_type));

  const initial: BatchFeedFormValues = defaultValues
    ? {
        name: defaultValues.name,
        description: defaultValues.description ?? '',
        source_type: defaultValues.source_type,
        source_connection_id: defaultValues.source_connection_id ?? '',
        source_schema: (defaultValues.source_config?.schema as string) ?? '',
        source_table: (defaultValues.source_config?.table as string) ?? '',
        source_where: (defaultValues.source_config?.where as string) ?? '',
        source_file: (defaultValues.source_config?.file as string) ?? '',
        source_delimiter: (defaultValues.source_config?.delimiter as string) ?? ',',
        source_encoding: (defaultValues.source_config?.encoding as string) ?? 'utf-8-sig',
        source_null_token: (defaultValues.source_config?.null_token as string) ?? '',
        source_business_date_from:
          (defaultValues.source_config?.business_date_from as string) === 'mtime' ? 'mtime' : 'filename',
        source_missing_rows:
          String(defaultValues.source_config?.missing_rows ?? 'keep').toLowerCase() === 'delete' ? 'delete' : 'keep',
        source_final_state: defaultValues.source_config?.final_state === true,
        destination_type: defaultValues.target_type ?? 'postgres',
        target_connection_id: defaultValues.target_connection_id ?? '',
        target_schema: defaultValues.target_schema,
        target_table: defaultValues.target_table,
        snowflake_database: (defaultValues.target_config?.database as string) ?? '',
        snowflake_warehouse: (defaultValues.target_config?.warehouse as string) ?? '',
        clickhouse_database: (defaultValues.target_config?.database as string) ?? '',
        load_mode: defaultValues.load_mode,
        watermark_column: defaultValues.watermark_column ?? '',
        snapshot_date_column: defaultValues.snapshot_date_column ?? 'snapshot_date',
        schedule_cron: defaultValues.schedule_cron ?? '',
        enabled: defaultValues.enabled,
        batch_size: defaultValues.batch_size,
        auto_create_target: defaultValues.auto_create_target,
        keep_history: defaultValues.keep_history ?? true,
        retention_months: defaultValues.retention_months ?? null,
        columns: defaultValues.columns.map((c) => ({
          source_column: c.source_column,
          source_type: c.source_type ?? null,
          target_column: c.target_column,
          target_type: c.target_type,
          transform: c.transform,
          nullable: c.nullable,
          is_primary_key: c.is_primary_key,
        })),
      }
    : {
        name: '',
        description: '',
        source_type: 'db2',
        source_connection_id: '',
        source_schema: 'CSNX',
        source_table: '',
        source_where: '',
        source_file: '',
        source_delimiter: ',',
        source_encoding: 'utf-8-sig',
        source_null_token: '',
        source_business_date_from: 'filename',
        source_missing_rows: 'keep',
        source_final_state: false,
        destination_type: 'postgres',
        target_connection_id: '',
        target_schema: 'public',
        target_table: '',
        snowflake_database: '',
        snowflake_warehouse: '',
        clickhouse_database: '',
        load_mode: 'full_refresh',
        watermark_column: '',
        snapshot_date_column: 'snapshot_date',
        schedule_cron: '0 2 * * *',
        enabled: true,
        batch_size: 5000,
        auto_create_target: true,
        keep_history: true,
        retention_months: 36,
        columns: [],
      };

  const {
    register,
    control,
    handleSubmit,
    watch,
    setValue,
    formState: { errors },
  } = useForm<BatchFeedFormValues>({
    resolver: zodResolver(batchFeedSchema),
    defaultValues: initial,
  });

  const { fields: columnFields, append: addColumn, remove: removeColumn, replace: replaceColumns } = useFieldArray({
    control,
    name: 'columns',
  });

  const loadMode = watch('load_mode');
  const sourceType = watch('source_type');
  const enabled = watch('enabled');
  const autoCreate = watch('auto_create_target');
  const keepHistory = watch('keep_history');
  const sourceConnectionId = watch('source_connection_id');
  const targetConnectionId = watch('target_connection_id');
  const selectedSourceConn = sourceConns.find((c) => c.id === sourceConnectionId);
  const selectedTargetConn = targetConns.find((c) => c.id === targetConnectionId);
  const sourceConnField = register('source_connection_id');
  const targetConnField = register('target_connection_id');

  function handleInvalid(errs: FieldErrors<BatchFeedFormValues>) {
    console.warn('BatchFeedForm validation failed:', errs);
    const flat = flattenErrors(errs);
    const summary = flat.length === 0
      ? 'Form has validation errors.'
      : flat.slice(0, 4).map((e) => `${e.path}: ${e.message}`).join('  •  ');
    const more = flat.length > 4 ? `  (+${flat.length - 4} more)` : '';
    addNotification({
      type: 'error',
      message: `Cannot save — fix these fields:  ${summary}${more}`,
      duration: 8000,
    });
  }

  async function handleDiscover() {
    const schema = watch('source_schema');
    const table = watch('source_table');
    const file = watch('source_file');
    const isCsv = watch('source_type') === 'csv';
    const connectionId = watch('source_connection_id');
    if (!connectionId) {
      addNotification({ type: 'error', message: 'Select a source connection before introspecting.' });
      return;
    }
    if (isCsv ? !file : !schema || !table) {
      addNotification({
        type: 'error',
        message: isCsv
          ? 'Set the snapshot file before introspecting.'
          : 'Set source schema and table before introspecting.',
      });
      return;
    }
    // A CSV carries no types, so discover reports every column as VARCHAR. It is for
    // building a new feed's column list, not for re-typing a converted one -- those keep
    // the exact DECIMAL(p,s) they already have from the DB2 catalog.
    try {
      const { columns } = await discover.mutateAsync({
        connectionId,
        sourceConfig: isCsv
          ? { file, delimiter: watch('source_delimiter'), encoding: watch('source_encoding') }
          : { schema, table },
      });
      if (columns.length === 0) {
        addNotification({ type: 'info', message: 'Source returned no columns.' });
        return;
      }
      replaceColumns(
        columns.map((c) => ({
          source_column: c.name,
          source_type: c.type,
          target_column: c.name.toLowerCase(),
          target_type: mapDb2TypeToPostgres(c.type),
          transform: null,
          nullable: c.nullable,
          is_primary_key: false,
        })),
      );
      addNotification({
        type: 'success',
        message: `Loaded ${columns.length} columns from ${isCsv ? file : schema + '.' + table}.`,
      });
    } catch (err) {
      addNotification({
        type: 'error',
        message: err instanceof Error ? err.message : 'Discover failed.',
      });
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit, handleInvalid)}>
      {/* Replication Details */}
      <Card title="Replication Details">
        <Input label="Name" error={errors.name?.message} {...register('name')} placeholder="e.g., scwt_item_master" />
        <TextArea label="Description" {...register('description')} placeholder="What does this replication load?" />
        <div className="flex items-center" style={{ gap: 10 }}>
          <Controller
            control={control}
            name="enabled"
            render={({ field }) => (
              <Toggle value={field.value} onChange={field.onChange} />
            )}
          />
          <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>
            {loadMode === 'cdc'
              ? (enabled ? 'Enabled — replicating changes as they commit' : 'Disabled — replication paused (offset is kept)')
              : (enabled ? 'Enabled — will run on schedule' : 'Disabled — schedule paused')}
          </span>
        </div>
      </Card>

      {/* Source */}
      <Card title="Source">
        <div>
          <Select
            label="Source Connection"
            options={sourceConns.map((c) => ({ value: c.id, label: c.name }))}
            placeholder="Select a connection…"
            error={errors.source_connection_id?.message}
            required
            {...sourceConnField}
            onChange={(e) => {
              sourceConnField.onChange(e);
              const conn = sourceConns.find((c) => c.id === e.target.value);
              if (conn) setValue('source_type', conn.conn_type);
            }}
          />
          {selectedSourceConn && (
            <span style={badgeStyle}>{typeLabel(selectedSourceConn.conn_type)}</span>
          )}
        </div>
        {sourceType === 'db2' && (
          <>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
              <Input label="Schema" {...register('source_schema')} error={errors.source_schema?.message} placeholder="CSNX" />
              <Input label="Table" {...register('source_table')} error={errors.source_table?.message} placeholder="SCWT_ITEM" />
            </div>
            <TextArea
              label="Row Filter (optional WHERE clause, raw SQL)"
              {...register('source_where')}
              placeholder="STATUS = 'A'"
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
          </>
        )}
        {sourceType === 'csv' && (
          <>
            <Input
              label="Snapshot file"
              {...register('source_file')}
              error={errors.source_file?.message}
              placeholder="SCWT_TASK_*.csv"
            />
            <p style={hintStyle}>
              Relative to the connection&rsquo;s drop folder. A glob takes the newest matching
              file, so dated daily drops work. The first load is a <strong>Seed Now</strong>
              &nbsp;straight into ClickHouse; every later drop is diffed against the previous
              one and published as changes.
            </p>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
              <Input label="Delimiter" {...register('source_delimiter')} placeholder="," />
              <Input label="Encoding" {...register('source_encoding')} placeholder="utf-8-sig" />
              <Input label="Null token" {...register('source_null_token')} placeholder="(empty cell)" />
            </div>
            <Select
              label="Business date from"
              options={[
                { value: 'filename', label: 'File name (e.g. SCWT_TASK_2026-09-29.csv)' },
                { value: 'mtime', label: 'File modification time' },
              ]}
              {...register('source_business_date_from')}
            />
            <p style={hintStyle}>
              The date the snapshot describes. History is partitioned and expired by it, so a
              wrong value ages rows out early.
            </p>
            <Select
              label="Rows missing from a later drop"
              options={[
                { value: 'keep', label: 'Keep them (a drop may hold only new and changed rows)' },
                { value: 'delete', label: 'Delete them (every drop is a full snapshot)' },
              ]}
              {...register('source_missing_rows')}
            />
            <div className="flex items-center" style={{ gap: 10 }}>
              <Controller
                control={control}
                name="source_final_state"
                render={({ field }) => <Toggle value={field.value} onChange={field.onChange} />}
              />
              <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>
                Final state: rows from this feed always win over another feed writing the same table
              </span>
            </div>
            <p style={hintStyle}>
              For a feed that carries the final version of rows another feed also writes, such as the
              ship tables over the plan tables: a later file from the other feed can then never
              overwrite them. Not for audit-sourced feeds.
            </p>
          </>
        )}
      </Card>

      {/* Target */}
      <Card title="Target">
        <div>
          <Select
            label="Target Connection"
            options={targetConns.map((c) => ({ value: c.id, label: c.name }))}
            placeholder="Select a connection…"
            error={errors.target_connection_id?.message}
            required
            {...targetConnField}
            onChange={(e) => {
              targetConnField.onChange(e);
              const conn = targetConns.find((c) => c.id === e.target.value);
              if (conn) setValue('destination_type', conn.conn_type as 'postgres' | 'snowflake' | 'clickhouse');
            }}
          />
          {selectedTargetConn && (
            <span style={badgeStyle}>{typeLabel(selectedTargetConn.conn_type)}</span>
          )}
        </div>
        {watch('destination_type') === 'snowflake' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Input
              label="Database (optional override)"
              {...register('snowflake_database')}
              placeholder="ct_snapshots"
            />
            <Input
              label="Warehouse (optional override)"
              {...register('snowflake_warehouse')}
              placeholder="CT_INGEST_WH"
            />
          </div>
        )}
        {watch('destination_type') === 'clickhouse' && (
          <div>
            <Input
              label="Database"
              {...register('clickhouse_database')}
              placeholder="ct_warehouse"
            />
            <p style={{ ...hintStyle, marginTop: 4, marginBottom: 0 }}>
              ClickHouse database to write into. If blank, falls back to the Schema field below, then the CLICKHOUSE_DATABASE env default.
            </p>
          </div>
        )}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <Input
            label={watch('destination_type') === 'clickhouse' ? 'Schema (database fallback)' : 'Schema'}
            {...register('target_schema')}
            error={errors.target_schema?.message}
            placeholder={watch('destination_type') === 'snowflake' ? 'PUBLIC' : 'public'}
          />
          <Input label="Table" {...register('target_table')} error={errors.target_table?.message} placeholder="scwt_item" />
        </div>
        <div className="flex items-center" style={{ gap: 10 }}>
          <Controller
            control={control}
            name="auto_create_target"
            render={({ field }) => (
              <Toggle value={field.value} onChange={field.onChange} />
            )}
          />
          <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>
            {autoCreate
              ? 'Auto-create target table on first run if it does not exist'
              : 'Target table must be created manually before first run'}
          </span>
        </div>
      </Card>

      {/* Schedule + Load Mode */}
      <Card title="Schedule & Load">
        {loadMode !== 'cdc' && (
          <Input
            label="Cron schedule"
            {...register('schedule_cron')}
            error={errors.schedule_cron?.message}
            placeholder="0 2 * * *"
            style={{ fontFamily: 'monospace', fontSize: 12 }}
          />
        )}
        <div>
          <label style={labelStyle}>Load Mode</label>
          <div className="flex" style={{ gap: 8, marginTop: 6 }}>
            {LOAD_MODES.map((mode) => {
              const selected = loadMode === mode.value;
              const disabled = mode.allowedTargets !== undefined && !mode.allowedTargets.includes(watch('destination_type') as 'postgres' | 'snowflake' | 'clickhouse');
              return (
                <button
                  key={mode.value}
                  type="button"
                  disabled={disabled}
                  title={disabled ? `Requires one of: ${mode.allowedTargets?.join(', ')}` : undefined}
                  onClick={() => setValue('load_mode', mode.value)}
                  style={{
                    flex: 1,
                    padding: '10px 14px',
                    borderRadius: 8,
                    fontSize: 12,
                    fontFamily: 'inherit',
                    cursor: disabled ? 'not-allowed' : 'pointer',
                    textAlign: 'left',
                    border: selected ? '2px solid var(--c-accent)' : '2px solid var(--c-border)',
                    background: selected ? 'var(--c-accent-light)' : 'transparent',
                    color: selected ? 'var(--c-accent)' : 'var(--c-text-secondary)',
                    opacity: disabled ? 0.45 : 1,
                  }}
                >
                  <div style={{ fontWeight: 600 }}>{mode.label}</div>
                  <div style={{ fontSize: 11, marginTop: 2, opacity: 0.85 }}>{mode.hint}</div>
                </button>
              );
            })}
          </div>
          {errors.load_mode && (
            <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{errors.load_mode.message}</p>
          )}
        </div>
        {loadMode === 'incremental' && (
          <Input
            label="Watermark column (target column name)"
            {...register('watermark_column')}
            error={errors.watermark_column?.message}
            placeholder="last_update_ts"
          />
        )}
        {loadMode === 'snapshot_append' && (
          <Input
            label="Snapshot date column"
            {...register('snapshot_date_column')}
            error={errors.snapshot_date_column?.message}
            placeholder="snapshot_date"
          />
        )}
        {loadMode === 'cdc' && (
          <>
            <div className="flex items-center" style={{ gap: 10 }}>
              <Controller
                control={control}
                name="keep_history"
                render={({ field }) => (
                  <Toggle value={field.value} onChange={field.onChange} />
                )}
              />
              <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>
                {keepHistory
                  ? `Keep change history — writes ${watch('target_table') || '<table>'}_raw alongside ${watch('target_table') || '<table>'}_current`
                  : `Current state only — writes ${watch('target_table') || '<table>'}_current (reference / code tables)`}
              </span>
            </div>
            {keepHistory && (
              <Input
                label="History retention, months (blank keeps forever)"
                type="number"
                {...register('retention_months')}
                error={errors.retention_months?.message}
                placeholder="36"
              />
            )}
            <p style={hintStyle}>
              The table's current rows are loaded once with <strong>Seed Now</strong> on the edit page. Enable the replication first so
              capture is already running; the seed can never overwrite a newer change.
            </p>
          </>
        )}
        <Input
          label={loadMode === 'cdc' ? 'Seed batch size (rows per insert)' : 'Batch size'}
          type="number"
          {...register('batch_size')}
          error={errors.batch_size?.message}
        />
      </Card>

      {/* Columns */}
      <Card
        title="Column Mappings"
        action={
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={handleDiscover}
            loading={discover.isPending}
          >
            <Wand2 style={{ width: 14, height: 14 }} />
            Introspect Source
          </Button>
        }
      >
        <p style={hintStyle}>
          Map source columns to target columns. Use "Introspect Source" to pre-populate from the source table.
          {loadMode === 'incremental' && ' Mark at least one column as the primary key for upsert.'}
          {loadMode === 'cdc' && ' Mark the primary key column(s) — they become the sorting key of the current-state table and are never nullable.'}
        </p>
        {(errors.columns as { message?: string } | undefined)?.message && (
          <p style={{ fontSize: 12, color: '#ef4444', marginBottom: 8 }}>
            {(errors.columns as { message?: string }).message}
          </p>
        )}

        {columnFields.length > 0 && (
          <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1.4fr 1.2fr 1.4fr 70px 70px 32px', gap: 6, marginBottom: 6 }}>
            <div style={headerCellStyle}>Source</div>
            <div style={headerCellStyle}>Target</div>
            <div style={headerCellStyle}>Type</div>
            <div style={headerCellStyle}>Transform</div>
            <div style={headerCellStyle}>Null</div>
            <div style={headerCellStyle}>PK</div>
            <div />
          </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {columnFields.map((field, idx) => (
            <div
              key={field.id}
              style={{ display: 'grid', gridTemplateColumns: '1.4fr 1.4fr 1.2fr 1.4fr 70px 70px 32px', gap: 6, alignItems: 'start' }}
            >
              <Input
                placeholder="DB2 column"
                error={errors.columns?.[idx]?.source_column?.message}
                {...register(`columns.${idx}.source_column`)}
              />
              <Input
                placeholder="postgres_column"
                error={errors.columns?.[idx]?.target_column?.message}
                {...register(`columns.${idx}.target_column`)}
              />
              <Input
                placeholder="text"
                list="batch-target-types"
                error={errors.columns?.[idx]?.target_type?.message}
                {...register(`columns.${idx}.target_type`)}
              />
              <Input
                placeholder="float(value)"
                {...register(`columns.${idx}.transform`)}
              />
              <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 8 }}>
                <Controller
                  control={control}
                  name={`columns.${idx}.nullable`}
                  render={({ field }) => <Checkbox checked={field.value} onChange={field.onChange} />}
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 8 }}>
                <Controller
                  control={control}
                  name={`columns.${idx}.is_primary_key`}
                  render={({ field }) => <Checkbox checked={field.value} onChange={field.onChange} />}
                />
              </div>
              <button
                type="button"
                onClick={() => removeColumn(idx)}
                style={{ padding: 8, borderRadius: 8, border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)', marginTop: 1 }}
              >
                <X style={{ width: 16, height: 16 }} />
              </button>
            </div>
          ))}
        </div>
        <datalist id="batch-target-types">
          {TARGET_TYPE_PRESETS.map((t) => (
            <option key={t} value={t} />
          ))}
        </datalist>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() =>
            addColumn({
              source_column: '',
              source_type: null,
              target_column: '',
              target_type: 'text',
              transform: null,
              nullable: true,
              is_primary_key: false,
            })
          }
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Column
        </Button>
      </Card>

      <div style={{ position: 'sticky', bottom: 0, background: 'var(--c-bg)', paddingTop: 16, marginTop: 16 }}>
        <Button type="submit" loading={loading} style={{ width: '100%' }}>
          {isEditing ? 'Update Replication' : 'Create Replication'}
        </Button>
      </div>
    </form>
  );
}

// --------- Human-friendly label for a connection's conn_type ---------
function typeLabel(type: string): string {
  const found = [...SOURCE_TYPES, ...DESTINATION_TYPES].find((t) => t.value === type);
  return found ? found.label : type;
}

// --------- Map common DB2 types to a reasonable Postgres default ---------
function mapDb2TypeToPostgres(db2: string): string {
  const t = db2.toUpperCase().trim();
  if (t.includes('CHAR') || t.includes('CLOB') || t.includes('VARCHAR')) return 'text';
  if (t === 'DATE') return 'date';
  if (t.includes('TIMESTAMP')) return 'timestamptz';
  if (t === 'TIME') return 'time';
  if (t === 'SMALLINT' || t === 'INTEGER' || t === 'INT') return 'integer';
  if (t === 'BIGINT') return 'bigint';
  // Introspect returns DECIMAL(p,s) / NUMERIC(p,s) with DB2's exact precision and scale;
  // keep it, so a DECIMAL(15,5) column is not silently rounded to 4 places.
  const dec = /^(?:DECIMAL|NUMERIC)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)$/.exec(t);
  if (dec) return `numeric(${dec[1]},${dec[2]})`;
  if (t === 'DECIMAL' || t === 'NUMERIC') return 'numeric(18,4)';
  if (t === 'DOUBLE' || t === 'REAL' || t === 'FLOAT') return 'double precision';
  return 'text';
}

// --------- styled bits used only here ---------
const labelStyle: React.CSSProperties = {
  display: 'block',
  fontSize: 11,
  fontWeight: 500,
  color: 'var(--c-text-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.04em',
};
const hintStyle: React.CSSProperties = {
  fontSize: 12,
  color: 'var(--c-text-muted)',
  marginBottom: 12,
};
const badgeStyle: React.CSSProperties = {
  display: 'inline-block',
  marginTop: 6,
  padding: '2px 8px',
  borderRadius: 999,
  fontSize: 11,
  fontWeight: 600,
  textTransform: 'uppercase',
  letterSpacing: '0.03em',
  color: 'var(--c-accent)',
  background: 'var(--c-accent-light)',
  border: '1px solid var(--c-border)',
};
const headerCellStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 500,
  color: 'var(--c-text-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.04em',
  textAlign: 'center',
};

function Card({ title, action, children }: { title: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div
      style={{
        background: 'var(--c-bg-card)',
        borderRadius: 12,
        border: '1px solid var(--c-border)',
        padding: 24,
        marginBottom: 16,
      }}
    >
      <div className="flex items-center justify-between" style={{ marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', margin: 0 }}>{title}</h3>
        {action}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>{children}</div>
    </div>
  );
}

function Toggle({ value, onChange }: { value: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!value)}
      style={{
        width: 40,
        height: 22,
        borderRadius: 11,
        border: 'none',
        cursor: 'pointer',
        background: value ? 'var(--c-accent)' : 'var(--c-border)',
        position: 'relative',
        transition: 'background 0.2s',
      }}
    >
      <span
        style={{
          position: 'absolute',
          top: 2,
          left: value ? 20 : 2,
          width: 18,
          height: 18,
          borderRadius: '50%',
          background: '#fff',
          transition: 'left 0.2s',
          boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
        }}
      />
    </button>
  );
}

function Checkbox({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <input
      type="checkbox"
      checked={checked}
      onChange={(e) => onChange(e.target.checked)}
      style={{ width: 16, height: 16, cursor: 'pointer' }}
    />
  );
}
