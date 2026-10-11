import { useRef, useState } from 'react';
import { useForm, useFieldArray, useWatch } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { Play } from 'lucide-react';
import { Input } from '../common/Input';
import { Select } from '../common/Select';
import { TextArea } from '../common/TextArea';
import { Button } from '../common/Button';
import { ReportCriteriaEditor } from './ReportCriteriaEditor';
import { ReportResultsTable } from './ReportResultsTable';
import { usePreviewReport } from '../../hooks/useReports';
import {
  COLUMN_FORMATS,
  EMPTY_REPORT_FORM,
  defaultParams,
  mergeColumns,
  reportFromForm,
  reportSchema,
  reportSlug,
  reportToForm,
  type ReportFormValues,
} from '../../lib/schemas/report';
import type { Report, ReportRunResponse } from '../../types/report';

interface ReportFormProps {
  defaultValues?: Report;
  isEditing?: boolean;
  /** Saves; resolves to the saved report (its learned columns go back into the form). */
  onSubmit: (data: ReportFormValues) => Promise<Report | void>;
  loading?: boolean;
}

/** Rows a test run fetches: enough to judge the result without a full page. */
const PREVIEW_LIMIT = 50;

const card: React.CSSProperties = {
  background: 'var(--c-bg-card)',
  borderRadius: 12,
  border: '1px solid var(--c-border)',
  padding: 24,
  marginBottom: 16,
};
const h3: React.CSSProperties = { fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 };
const hint: React.CSSProperties = { fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 };

function ErrorPanel({ title, message }: { title: string; message: string }) {
  return (
    <div
      role="alert"
      style={{
        border: '1px solid #fecaca', background: '#fef2f2', color: '#b91c1c', borderRadius: 8,
        padding: '10px 12px', fontSize: 12, marginTop: 12,
      }}
    >
      <strong style={{ display: 'block', marginBottom: 2 }}>{title}</strong>
      <span style={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace' }}>{message}</span>
    </div>
  );
}

export function ReportForm({ defaultValues, isEditing, onSubmit, loading }: ReportFormProps) {
  const { register, control, handleSubmit, getValues, setValue, trigger, formState: { errors } } = useForm<ReportFormValues>({
    resolver: zodResolver(reportSchema),
    defaultValues: defaultValues ? reportToForm(defaultValues) : EMPTY_REPORT_FORM,
  });
  const { fields: columnFields, replace: replaceColumns } = useFieldArray({ control, name: 'columns' });
  const columns = useWatch({ control, name: 'columns' }) ?? [];
  const columnKeys = columns.map((c) => c.k);

  const preview = usePreviewReport();
  const [result, setResult] = useState<ReportRunResponse | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  // On create the id follows the name until it is typed into.
  const idTouched = useRef(!!isEditing);
  const nameField = register('name');
  const idField = register('id');

  async function testRun() {
    setRunError(null);
    const ok = await trigger(['sql', 'params', 'row_limit']);
    if (!ok) {
      setRunError('Fix the highlighted fields first.');
      return;
    }
    const values = getValues();
    try {
      // Columns go empty so the server learns them from the SQL as it is now; the
      // labels/formats already set are kept below for keys that still exist.
      const res = await preview.mutateAsync({
        report: { ...reportFromForm({ ...values, name: values.name || 'Test run' }), columns: [] },
        params: defaultParams(values.params),
        limit: Math.min(PREVIEW_LIMIT, Number(values.row_limit) || PREVIEW_LIMIT),
      });
      setResult(res);
      replaceColumns(mergeColumns(values.columns, res.columns));
    } catch (err) {
      setResult(null);
      setRunError(err instanceof Error ? err.message : 'Test run failed.');
    }
  }

  async function submit(values: ReportFormValues) {
    setSaveError(null);
    try {
      const saved = await onSubmit(values);
      if (saved) replaceColumns(saved.columns);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : 'Save failed.');
    }
  }

  return (
    <form onSubmit={handleSubmit(submit)}>
      {/* Report Details */}
      <div style={card}>
        <h3 style={h3}>Report Details</h3>
        {defaultValues?.visibility === 'system' && (
          <p style={{ ...hint, color: '#ca8a04' }}>
            A product-supplied report. You can edit it here, but a later product update may replace your changes.
          </p>
        )}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input
            label="Name"
            error={errors.name?.message}
            placeholder="e.g., Assignments by ship date"
            {...nameField}
            onChange={(e) => {
              nameField.onChange(e);
              if (!idTouched.current) setValue('id', reportSlug(e.target.value), { shouldValidate: !!errors.id });
            }}
          />
          <Input
            label="ID"
            error={errors.id?.message}
            placeholder="e.g., assignments_by_ship_date"
            disabled={isEditing}
            style={{ fontFamily: 'monospace', fontSize: 12, ...(isEditing ? { opacity: 0.6 } : {}) }}
            {...idField}
            onChange={(e) => {
              idTouched.current = true;
              idField.onChange(e);
            }}
          />
          <div className="flex" style={{ gap: 12, flexWrap: 'wrap' }}>
            <div style={{ flex: 2, minWidth: 200 }}>
              <Input label="Category" error={errors.category?.message} placeholder="e.g., Operations" {...register('category')} />
            </div>
            <div style={{ flex: 1, minWidth: 140 }}>
              <Select
                label="Visibility"
                options={[
                  { value: 'system', label: 'System' },
                  { value: 'shared', label: 'Shared' },
                  { value: 'private', label: 'Private' },
                ]}
                {...register('visibility')}
              />
            </div>
            <div style={{ flex: 1, minWidth: 120 }}>
              <Input label="Row limit" type="number" min={1} max={1000} error={errors.row_limit?.message} {...register('row_limit')} />
            </div>
          </div>
          <TextArea label="Description" error={errors.description?.message} placeholder="What does this report show?" {...register('description')} />
        </div>
      </div>

      {/* SQL */}
      <div style={card}>
        <h3 style={h3}>SQL</h3>
        <p style={hint}>
          One SELECT over catalogued tables, fully qualified (e.g. <code>ct_reporting.dv_assignment</code>). No SETTINGS
          or FORMAT. Column aliases become the report's column keys.
        </p>
        <TextArea
          aria-label="SQL"
          error={errors.sql?.message}
          rows={12}
          spellCheck={false}
          placeholder={'SELECT warehouse_code AS warehouse, ship_date, case_qty AS cases\nFROM ct_reporting.dv_assignment'}
          style={{ fontFamily: 'monospace', fontSize: 12, lineHeight: 1.5 }}
          {...register('sql')}
        />
      </div>

      {/* Criteria */}
      <div style={card}>
        <h3 style={h3}>Criteria</h3>
        <ReportCriteriaEditor
          control={control}
          register={register}
          setValue={setValue}
          errors={errors}
          columnKeys={columnKeys}
        />
      </div>

      {/* Test run */}
      <div style={card}>
        <div className="flex items-center justify-between" style={{ marginBottom: 12 }}>
          <h3 style={{ ...h3, marginBottom: 0 }}>Test Run</h3>
          <Button type="button" variant="secondary" onClick={testRun} loading={preview.isPending}>
            <Play style={{ width: 14, height: 14 }} />
            Test run
          </Button>
        </div>
        <p style={hint}>
          Runs the current definition with each criterion's default, without saving. Fills in the columns below.
        </p>
        {runError && <ErrorPanel title="Test run failed" message={runError} />}
        {result && <ReportResultsTable result={result} columns={columns} />}
      </div>

      {/* Columns */}
      <div style={card}>
        <h3 style={h3}>Columns</h3>
        {columnFields.length === 0 ? (
          <p style={{ fontSize: 13, color: 'var(--c-text-muted)', margin: 0 }}>
            Learned from the SQL on a test run or save.
          </p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.5fr 130px 110px', gap: 8, fontSize: 11, fontWeight: 600, color: 'var(--c-text-label)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              <span>Key</span><span>Label</span><span>Format</span><span>Align</span>
            </div>
            {columnFields.map((field, index) => (
              <div key={field.id} data-testid={`column-${field.k}`} style={{ display: 'grid', gridTemplateColumns: '1fr 1.5fr 130px 110px', gap: 8, alignItems: 'center' }}>
                <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--c-text)', overflow: 'hidden', textOverflow: 'ellipsis' }}>{field.k}</span>
                <Input aria-label={`${field.k} label`} error={errors.columns?.[index]?.label?.message} {...register(`columns.${index}.label`)} />
                <Select aria-label={`${field.k} format`} options={COLUMN_FORMATS.map((f) => ({ value: f, label: f }))} {...register(`columns.${index}.format`)} />
                <Select aria-label={`${field.k} align`} options={[{ value: 'left', label: 'left' }, { value: 'right', label: 'right' }]} {...register(`columns.${index}.align`)} />
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Default sort */}
      <div style={card}>
        <h3 style={h3}>Default Sort</h3>
        <div className="flex" style={{ gap: 12 }}>
          <div style={{ flex: 2 }}>
            {columnKeys.length > 0 ? (
              <Select
                aria-label="Sort column"
                placeholder="(none: the SQL's order)"
                options={columnKeys.map((k) => ({ value: k, label: k }))}
                {...register('sort_column')}
              />
            ) : (
              <Input aria-label="Sort column" placeholder="Column key (test run to pick from a list)" {...register('sort_column')} />
            )}
          </div>
          <div style={{ flex: 1 }}>
            <Select
              aria-label="Sort direction"
              options={[{ value: 'asc', label: 'Ascending' }, { value: 'desc', label: 'Descending' }]}
              {...register('sort_dir')}
            />
          </div>
        </div>
      </div>

      {saveError && <ErrorPanel title="Not saved" message={saveError} />}

      {/* Submit */}
      <div style={{ position: 'sticky', bottom: 0, background: 'var(--c-bg)', paddingTop: 16, marginTop: 16 }}>
        <Button type="submit" loading={loading} style={{ width: '100%' }}>
          {isEditing ? 'Update Report' : 'Create Report'}
        </Button>
      </div>
    </form>
  );
}
