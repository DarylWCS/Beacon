import { useState } from 'react';
import { useFieldArray, useWatch, type Control, type FieldErrors, type UseFormRegister, type UseFormSetValue } from 'react-hook-form';
import { Plus, X } from 'lucide-react';
import { Input } from '../common/Input';
import { Select } from '../common/Select';
import { TextArea } from '../common/TextArea';
import { Button } from '../common/Button';
import {
  DATE_RANGE_PRESETS,
  PARAM_TYPES,
  emptyParam,
  type ReportFormValues,
} from '../../lib/schemas/report';

interface CriteriaEditorProps {
  control: Control<ReportFormValues>;
  register: UseFormRegister<ReportFormValues>;
  setValue: UseFormSetValue<ReportFormValues>;
  errors: FieldErrors<ReportFormValues>;
  /** Output column keys, once a test run or save has learned them. */
  columnKeys: string[];
}

const hint: React.CSSProperties = { fontSize: 12, color: 'var(--c-text-muted)', margin: 0 };
const NO_COLUMN = '';
const OTHER_COLUMN = '__other__';

export function ReportCriteriaEditor({ control, register, setValue, errors, columnKeys }: CriteriaEditorProps) {
  const { fields, append, remove } = useFieldArray({ control, name: 'params' });

  return (
    <div>
      <div style={{ ...hint, marginBottom: 12, display: 'flex', flexDirection: 'column', gap: 4 }}>
        <span>
          <strong style={{ color: 'var(--c-text-secondary)' }}>Filter on a column:</strong> the criterion filters the
          report's output on that column, and the SQL needs nothing. Text matches if it contains the value (any case);
          select and number match exactly; a date matches that day; a date range matches from..to.
        </span>
        <span>
          <strong style={{ color: 'var(--c-text-secondary)' }}>No column:</strong> use it in the SQL as a placeholder,{' '}
          <code>{'{name:Type}'}</code> (a date range gives <code>{'{name_from:DateTime}'}</code> and{' '}
          <code>{'{name_to:DateTime}'}</code>). Needed to filter before a GROUP BY. Such a criterion must be required
          or have a default.
        </span>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {fields.map((field, index) => (
          <CriterionRow
            key={field.id}
            index={index}
            control={control}
            register={register}
            setValue={setValue}
            errors={errors}
            columnKeys={columnKeys}
            onRemove={() => remove(index)}
          />
        ))}
      </div>

      <Button type="button" variant="ghost" size="sm" onClick={() => append(emptyParam())} style={{ marginTop: 12 }}>
        <Plus style={{ width: 14, height: 14 }} />
        Add Criterion
      </Button>
    </div>
  );
}

interface CriterionRowProps extends CriteriaEditorProps {
  index: number;
  onRemove: () => void;
}

function CriterionRow({ index, control, register, setValue, errors, columnKeys, onRemove }: CriterionRowProps) {
  const p = useWatch({ control, name: `params.${index}` });
  const e = errors.params?.[index];
  const type = p?.type ?? 'text';
  const column = p?.column ?? '';
  const [otherColumn, setOtherColumn] = useState(() => !!column && !columnKeys.includes(column));
  const showColumnText = columnKeys.length === 0 || otherColumn;
  const prefix = `Criterion ${index + 1}`;

  return (
    <div
      data-testid={`criterion-${index}`}
      style={{ border: '1px solid var(--c-border)', borderRadius: 10, padding: 16, position: 'relative' }}
    >
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Remove ${prefix}`}
        style={{
          position: 'absolute', top: 8, right: 8, padding: 6, borderRadius: 8, border: 'none',
          background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)',
        }}
      >
        <X style={{ width: 16, height: 16 }} />
      </button>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 160px', gap: 12, paddingRight: 28 }}>
        <Input
          label="Name"
          id={`params.${index}.name`}
          aria-label={`${prefix} name`}
          placeholder="e.g. ship_date"
          error={e?.name?.message}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
          {...register(`params.${index}.name`)}
        />
        <Input
          label="Label"
          id={`params.${index}.label`}
          aria-label={`${prefix} label`}
          placeholder="e.g. Ship date"
          error={e?.label?.message}
          {...register(`params.${index}.label`)}
        />
        <Select
          label="Type"
          id={`params.${index}.type`}
          aria-label={`${prefix} type`}
          options={PARAM_TYPES}
          {...register(`params.${index}.type`)}
        />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginTop: 12 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {columnKeys.length > 0 && (
            <Select
              label="Filter on column"
              id={`params.${index}.column_pick`}
              aria-label={`${prefix} column`}
              value={otherColumn ? OTHER_COLUMN : columnKeys.includes(column) ? column : NO_COLUMN}
              onChange={(ev) => {
                const v = ev.target.value;
                if (v === OTHER_COLUMN) {
                  setOtherColumn(true);
                } else {
                  setOtherColumn(false);
                  setValue(`params.${index}.column`, v, { shouldDirty: true });
                }
              }}
              options={[
                { value: NO_COLUMN, label: '(none: placeholder in the SQL)' },
                ...columnKeys.map((k) => ({ value: k, label: k })),
                { value: OTHER_COLUMN, label: 'Other…' },
              ]}
            />
          )}
          {showColumnText && (
            <Input
              label={columnKeys.length === 0 ? 'Filter on column' : undefined}
              id={`params.${index}.column`}
              aria-label={columnKeys.length === 0 ? `${prefix} column` : `${prefix} column name`}
              placeholder="Output column, or empty for a SQL placeholder"
              style={{ fontFamily: 'monospace', fontSize: 12 }}
              {...register(`params.${index}.column`)}
            />
          )}
        </div>
        <DefaultField index={index} type={type} preset={p?.default_preset ?? ''} register={register} errors={errors} prefix={prefix} />
      </div>

      {type === 'select' && (
        <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
          <Select
            label="Choices"
            id={`params.${index}.options_source`}
            aria-label={`${prefix} choices`}
            options={[
              { value: 'column', label: 'Values found in the filtered column' },
              { value: 'fixed', label: 'Fixed list' },
              { value: 'sql', label: 'From a query' },
            ]}
            {...register(`params.${index}.options_source`)}
          />
          {p?.options_source === 'fixed' && (
            <Input
              id={`params.${index}.options_text`}
              aria-label={`${prefix} options`}
              placeholder="Comma-separated, e.g. OPEN, PICKED, SHIPPED"
              error={e?.options_text?.message}
              {...register(`params.${index}.options_text`)}
            />
          )}
          {p?.options_source === 'sql' && (
            <TextArea
              id={`params.${index}.options_sql`}
              aria-label={`${prefix} options SQL`}
              placeholder="SELECT DISTINCT status FROM ct_reporting.dv_assignment ORDER BY 1"
              rows={2}
              error={e?.options_sql?.message}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
              {...register(`params.${index}.options_sql`)}
            />
          )}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: 12, marginTop: 12, alignItems: 'end' }}>
        <label className="flex items-center" style={{ gap: 8, cursor: 'pointer', fontSize: 13, color: 'var(--c-text)', paddingBottom: 8 }}>
          <input type="checkbox" aria-label={`${prefix} required`} {...register(`params.${index}.required`)} />
          Required
        </label>
        <Input
          label="Help"
          id={`params.${index}.help`}
          aria-label={`${prefix} help`}
          placeholder="Shown next to the criterion on the card (optional)"
          {...register(`params.${index}.help`)}
        />
      </div>
      {e?.required?.message && (
        <p style={{ marginTop: 6, fontSize: 12, color: '#ef4444' }}>{e.required.message}</p>
      )}
    </div>
  );
}

interface DefaultFieldProps {
  index: number;
  type: string;
  preset: string;
  register: UseFormRegister<ReportFormValues>;
  errors: FieldErrors<ReportFormValues>;
  prefix: string;
}

function DefaultField({ index, type, preset, register, errors, prefix }: DefaultFieldProps) {
  const e = errors.params?.[index];
  if (type === 'date_range') {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
        <Select
          label="Default"
          id={`params.${index}.default_preset`}
          aria-label={`${prefix} default`}
          options={[
            { value: '', label: '(none)' },
            ...DATE_RANGE_PRESETS,
            { value: 'custom', label: 'Custom dates…' },
          ]}
          {...register(`params.${index}.default_preset`)}
        />
        {preset === 'custom' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <Input type="date" aria-label={`${prefix} default from`} error={e?.default_from?.message} {...register(`params.${index}.default_from`)} />
            <Input type="date" aria-label={`${prefix} default to`} error={e?.default_to?.message} {...register(`params.${index}.default_to`)} />
          </div>
        )}
      </div>
    );
  }
  return (
    <Input
      label="Default"
      id={`params.${index}.default_value`}
      aria-label={`${prefix} default`}
      type={type === 'date' ? 'date' : type === 'number' ? 'number' : 'text'}
      step={type === 'number' ? 'any' : undefined}
      placeholder={type === 'select' ? 'One of the choices (optional)' : 'Optional'}
      error={e?.default_value?.message}
      {...register(`params.${index}.default_value`)}
    />
  );
}
