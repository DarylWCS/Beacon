import { useRef } from 'react';
import { useForm, useFieldArray } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { eventTypeSchema, type EventTypeFormValues } from '../../lib/schemas/event';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X, Upload } from 'lucide-react';
import { EVENT_FIELD_TYPES } from '../../lib/constants';
import { useNotificationStore } from '../../store/notifications';
import * as XLSX from 'xlsx';
import type { EventType } from '../../types/event';

interface EventFormProps {
  defaultValues?: EventType;
  isEditing?: boolean;
  onSubmit: (data: EventTypeFormValues) => void;
  loading?: boolean;
}

const fieldTypeOptions = EVENT_FIELD_TYPES.map((t) => ({ value: t, label: t }));

const VALID_TYPES = new Set(EVENT_FIELD_TYPES);

/** Normalize a type string from the spreadsheet to a valid EventField type. */
function normalizeType(raw: string): 'string' | 'number' | 'boolean' | 'date' {
  const lower = raw.trim().toLowerCase();
  if (VALID_TYPES.has(lower as typeof EVENT_FIELD_TYPES[number])) {
    return lower as 'string' | 'number' | 'boolean' | 'date';
  }
  // Common aliases
  if (['int', 'integer', 'float', 'double', 'decimal', 'numeric', 'bigint', 'smallint'].includes(lower)) return 'number';
  if (['bool', 'bit', 'flag', 'yn'].includes(lower)) return 'boolean';
  if (['datetime', 'timestamp', 'time', 'dateonly'].includes(lower)) return 'date';
  if (['varchar', 'char', 'text', 'nvarchar', 'clob', 'nchar'].includes(lower)) return 'string';
  return 'string';
}

export function EventForm({ defaultValues, isEditing, onSubmit, loading }: EventFormProps) {
  const addNotification = useNotificationStore((s) => s.addNotification);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { register, control, handleSubmit, watch, setValue, formState: { errors } } = useForm<EventTypeFormValues>({
    resolver: zodResolver(eventTypeSchema),
    defaultValues: defaultValues
      ? {
          name: defaultValues.name,
          description: defaultValues.description,
          fields: defaultValues.fields,
          enable_current_table: defaultValues.enable_current_table ?? false,
          current_entity_key: defaultValues.current_entity_key ?? [],
          current_version_field: defaultValues.current_version_field ?? '',
        }
      : {
          name: '', description: '', fields: [{ name: '', type: 'string' }],
          enable_current_table: false, current_entity_key: [], current_version_field: '',
        },
  });

  const watchedFields = watch('fields');
  const enableCurrent = watch('enable_current_table');
  const entityKey = watch('current_entity_key') ?? [];
  const fieldNameOptions = (watchedFields ?? [])
    .map((f) => f?.name)
    .filter((n): n is string => !!n && n.trim().length > 0);

  const { fields, append, remove, replace } = useFieldArray({ control, name: 'fields' });

  function handleImport(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        const data = new Uint8Array(evt.target?.result as ArrayBuffer);
        const workbook = XLSX.read(data, { type: 'array' });
        const sheet = workbook.Sheets[workbook.SheetNames[0]];
        const rows: unknown[][] = XLSX.utils.sheet_to_json(sheet, { header: 1 });

        if (rows.length === 0) {
          addNotification({ type: 'error', message: 'Spreadsheet is empty.' });
          return;
        }

        // Detect header row -- look for columns named "name"/"field" and "type"
        let startRow = 0;
        let nameCol = 0;
        let typeCol = 1;

        const firstRow = rows[0].map((c) => String(c ?? '').toLowerCase().trim());
        const nameIdx = firstRow.findIndex((c) => ['name', 'field', 'field_name', 'field name', 'column', 'column_name'].includes(c));
        const typeIdx = firstRow.findIndex((c) => ['type', 'data_type', 'data type', 'datatype', 'field_type', 'field type'].includes(c));

        if (nameIdx >= 0 && typeIdx >= 0) {
          nameCol = nameIdx;
          typeCol = typeIdx;
          startRow = 1; // skip header
        }

        const imported: { name: string; type: 'string' | 'number' | 'boolean' | 'date' }[] = [];

        for (let i = startRow; i < rows.length; i++) {
          const row = rows[i];
          const name = String(row[nameCol] ?? '').trim();
          const rawType = String(row[typeCol] ?? '').trim();

          if (!name) continue;

          imported.push({
            name,
            type: rawType ? normalizeType(rawType) : 'string',
          });
        }

        if (imported.length === 0) {
          addNotification({ type: 'error', message: 'No valid fields found in spreadsheet.' });
          return;
        }

        replace(imported);
        addNotification({ type: 'success', message: `Imported ${imported.length} fields from spreadsheet.` });
      } catch {
        addNotification({ type: 'error', message: 'Failed to read spreadsheet. Ensure it is a valid .xlsx or .xls file.' });
      }
    };
    reader.readAsArrayBuffer(file);

    // Reset input so the same file can be selected again
    e.target.value = '';
  }

  return (
    <form onSubmit={handleSubmit((data) =>
        onSubmit({
          ...data,
          current_version_field: data.current_version_field ? data.current_version_field : null,
          current_entity_key: data.enable_current_table ? data.current_entity_key : [],
        })
      )}>
      {/* Event Type Details */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
          marginBottom: 16,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 }}>
          Event Type Details
        </h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input label="Name" error={errors.name?.message} {...register('name')} placeholder="e.g., delivery" />
          <TextArea label="Description" error={errors.description?.message} {...register('description')} placeholder="What does this event represent?" />
        </div>
      </div>

      {/* Fields */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
        }}
      >
        <div className="flex items-center justify-between" style={{ marginBottom: 16 }}>
          <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', margin: 0 }}>
            Fields
          </h3>
          <div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".xlsx,.xls,.csv"
              onChange={handleImport}
              style={{ display: 'none' }}
            />
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload style={{ width: 14, height: 14 }} />
              Import from Spreadsheet
            </Button>
          </div>
        </div>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          Add fields manually or import from an Excel/CSV file with columns: <strong>name</strong> and <strong>type</strong>.
        </p>
        {errors.fields?.root && (
          <p style={{ marginBottom: 12, fontSize: 12, color: '#ef4444' }}>{errors.fields.root.message}</p>
        )}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {fields.map((field, index) => (
            <div key={field.id} className="flex items-start" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="Field name"
                  error={errors.fields?.[index]?.name?.message}
                  {...register(`fields.${index}.name`)}
                />
              </div>
              <div style={{ width: 140 }}>
                <Select
                  options={fieldTypeOptions}
                  error={errors.fields?.[index]?.type?.message}
                  {...register(`fields.${index}.type`)}
                />
              </div>
              <button
                type="button"
                onClick={() => fields.length > 1 && remove(index)}
                disabled={fields.length <= 1}
                style={{
                  padding: 8,
                  borderRadius: 8,
                  border: 'none',
                  background: 'transparent',
                  cursor: fields.length <= 1 ? 'default' : 'pointer',
                  color: fields.length <= 1 ? 'var(--c-border)' : 'var(--c-text-label)',
                  marginTop: 1,
                }}
              >
                <X style={{ width: 16, height: 16 }} />
              </button>
            </div>
          ))}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => append({ name: '', type: 'string' })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Field
        </Button>
      </div>

      {/* Current-state table */}
      <div
        style={{
          background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)',
          padding: 24, marginTop: 16,
        }}
      >
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>
          <input type="checkbox" {...register('enable_current_table')} />
          Maintain a current-state table
        </label>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 8 }}>
          When enabled, a latest-row-per-entity ClickHouse table is kept up to date from this event's raw log.
        </p>

        {enableCurrent && (
          <div style={{ marginTop: 16, display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text-label)', marginBottom: 8 }}>
                Entity key (one or more fields)
              </div>
              {fieldNameOptions.length === 0 && (
                <p style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>Add named fields above first.</p>
              )}
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                {fieldNameOptions.map((name) => (
                  <label key={name} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
                    <input
                      type="checkbox"
                      checked={entityKey.includes(name)}
                      onChange={(e) => {
                        const next = e.target.checked
                          ? [...entityKey, name]
                          : entityKey.filter((k) => k !== name);
                        setValue('current_entity_key', next, { shouldValidate: true });
                      }}
                    />
                    {name}
                  </label>
                ))}
              </div>
              {errors.current_entity_key && (
                <p style={{ marginTop: 6, fontSize: 12, color: '#ef4444' }}>
                  {(errors.current_entity_key as unknown as { message?: string }).message
                    ?? errors.current_entity_key.root?.message}
                </p>
              )}
            </div>

            <div style={{ maxWidth: 280 }}>
              <Select
                label="Version field (optional)"
                error={errors.current_version_field?.message}
                {...register('current_version_field')}
                options={[
                  { value: '', label: 'Ingestion time (default)' },
                  ...fieldNameOptions.map((n) => ({ value: n, label: n })),
                ]}
              />
            </div>
          </div>
        )}
      </div>

      {/* Submit */}
      <div
        style={{
          position: 'sticky',
          bottom: 0,
          background: 'var(--c-bg)',
          paddingTop: 16,
          marginTop: 16,
        }}
      >
        <Button type="submit" loading={loading} style={{ width: '100%' }}>
          {isEditing ? 'Update Event Type' : 'Create Event Type'}
        </Button>
      </div>
    </form>
  );
}
