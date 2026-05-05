import { useForm, useFieldArray, Controller, type FieldErrors } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { cdcMappingSchema, type CDCMappingFormValues } from '../../lib/schemas/cdcMapping';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X, Wand2, Trash2 } from 'lucide-react';
import { useEvents } from '../../hooks/useEvents';
import { useNotificationStore } from '../../store/notifications';
import type { CDCMapping, CDCOperation } from '../../types/cdcMapping';

function flattenErrors(node: unknown, prefix = ''): { path: string; message: string }[] {
  if (!node || typeof node !== 'object') return [];
  const obj = node as Record<string, unknown>;
  // Leaf: react-hook-form FieldError has `type: string` and usually `message: string`
  if (typeof obj.type === 'string' && typeof obj.message === 'string') {
    return [{ path: prefix.replace(/\.$/, '') || '(form)', message: obj.message }];
  }
  const out: { path: string; message: string }[] = [];
  for (const key of Object.keys(obj)) {
    const child = obj[key];
    if (child === undefined) continue;
    const nextPrefix = prefix ? `${prefix}${key}.` : `${key}.`;
    out.push(...flattenErrors(child, nextPrefix));
  }
  return out;
}

interface CDCMappingFormProps {
  defaultValues?: CDCMapping;
  isEditing?: boolean;
  onSubmit: (data: CDCMappingFormValues) => void;
  loading?: boolean;
}

const ALL_OPERATIONS: CDCOperation[] = ['INSERT', 'UPDATE', 'DELETE'];

export function CDCMappingForm({ defaultValues: rawDefaults, isEditing, onSubmit, loading }: CDCMappingFormProps) {
  // Normalize defaultValues -- ensure all array fields exist (handles data from before these fields were added)
  const defaultValues = rawDefaults ? {
    ...rawDefaults,
    computed_fields: rawDefaults.computed_fields ?? [],
    lookups: rawDefaults.lookups ?? [],
    change_columns: rawDefaults.change_columns ?? [],
    row_filter: rawDefaults.row_filter ?? '',
    trigger_field: rawDefaults.trigger_field ?? '',
    trigger_from: rawDefaults.trigger_from ?? '',
    trigger_to: rawDefaults.trigger_to ?? '',
  } : undefined;

  const { data: eventsData } = useEvents();
  const eventTypes = eventsData?.data ?? [];
  const eventTypeOptions = eventTypes.map((e) => ({ value: e.name, label: e.name }));

  const addNotification = useNotificationStore((s) => s.addNotification);

  function handleInvalid(errs: FieldErrors<CDCMappingFormValues>) {
    // Log full error tree to console so dev tools can diagnose unexpected blocks
    console.warn('CDCMappingForm validation failed:', errs);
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
    // Scroll the first invalid input into view
    const firstPath = flat[0]?.path;
    if (firstPath && firstPath !== '(form)') {
      const el = document.querySelector<HTMLElement>(`[name="${CSS.escape(firstPath)}"]`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        el.focus({ preventScroll: true });
      }
    }
  }

  const { register, control, handleSubmit, watch, setValue, formState: { errors } } = useForm<CDCMappingFormValues>({
    resolver: zodResolver(cdcMappingSchema),
    defaultValues: defaultValues
      ? {
          name: defaultValues.name,
          source_table: defaultValues.source_table,
          source_schema: defaultValues.source_schema,
          operations: defaultValues.operations,
          event_type: defaultValues.event_type,
          field_mappings: defaultValues.field_mappings.map((fm) => ({
            source_column: fm.source_column,
            target_field: fm.target_field,
            transform: fm.transform,
          })),
          computed_fields: defaultValues.computed_fields || [],
          lookups: defaultValues.lookups || [],
          change_columns: defaultValues.change_columns || [],
          row_filter: defaultValues.row_filter || '',
          trigger_field: defaultValues.trigger_field || '',
          trigger_from: defaultValues.trigger_from || '',
          trigger_to: defaultValues.trigger_to || '',
          active: defaultValues.active,
          description: defaultValues.description,
        }
      : {
          name: '', source_table: '', source_schema: 'CSNX', operations: [],
          event_type: '', field_mappings: [{ source_column: '', target_field: '', transform: null }],
          computed_fields: [],
          lookups: [],
          change_columns: [],
          row_filter: '',
          trigger_field: '', trigger_from: '', trigger_to: '',
          active: true, description: '',
        },
  });

  const { fields: fieldMappings, append: addFieldMapping, remove: removeFieldMapping, replace: replaceFieldMappings } = useFieldArray({
    control,
    name: 'field_mappings',
  });

  const { fields: computedFields, append: addComputedField, remove: removeComputedField } = useFieldArray({
    control,
    name: 'computed_fields',
  });

  const { fields: lookupFields, append: addLookup, remove: removeLookup } = useFieldArray({
    control,
    name: 'lookups',
  });

  const { fields: changeColumnFields, append: addChangeColumn, remove: removeChangeColumn } = useFieldArray({
    control,
    // @ts-expect-error -- useFieldArray expects objects but we use string array workaround
    name: 'change_columns',
  });

  const selectedOps = watch('operations') || [];
  const selectedEventType = watch('event_type');
  const isActive = watch('active');

  const selectedEvent = eventTypes.find((e) => e.name === selectedEventType);

  function populateFromEvent() {
    if (!selectedEvent) return;
    const mappings = selectedEvent.fields.map((f) => ({
      source_column: '',
      target_field: f.name,
      transform: null,
    }));
    replaceFieldMappings(mappings);
  }

  function toggleOperation(op: CDCOperation) {
    const current = selectedOps;
    if (current.includes(op)) {
      setValue('operations', current.filter((o) => o !== op));
    } else {
      setValue('operations', [...current, op]);
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit, handleInvalid)}>
      {/* Mapping Details */}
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
          Mapping Details
        </h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input label="Name" error={errors.name?.message} {...register('name')} placeholder="e.g., Shipment Header to Delivery" />

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Input label="Source Schema" error={errors.source_schema?.message} {...register('source_schema')} placeholder="e.g., CSNX" />
            <Input label="Source Table" error={errors.source_table?.message} {...register('source_table')} placeholder="e.g., SHIPMENT_HEADER" />
          </div>

          {/* Operations */}
          <div>
            <label
              style={{
                display: 'block',
                fontSize: 11,
                fontWeight: 500,
                color: 'var(--c-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
                marginBottom: 8,
              }}
            >
              Operations
            </label>
            <div className="flex" style={{ gap: 8 }}>
              {ALL_OPERATIONS.map((op) => {
                const isSelected = selectedOps.includes(op);
                return (
                  <button
                    key={op}
                    type="button"
                    onClick={() => toggleOperation(op)}
                    style={{
                      padding: '6px 14px',
                      borderRadius: 8,
                      fontSize: 12,
                      fontWeight: 500,
                      fontFamily: 'inherit',
                      cursor: 'pointer',
                      transition: 'all 0.15s',
                      border: isSelected ? '2px solid var(--c-accent)' : '2px solid var(--c-border)',
                      background: isSelected ? 'var(--c-accent-light)' : 'transparent',
                      color: isSelected ? 'var(--c-accent)' : 'var(--c-text-secondary)',
                    }}
                  >
                    {op}
                  </button>
                );
              })}
            </div>
            {errors.operations && (
              <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{errors.operations.message}</p>
            )}
          </div>

          <Select
            label="Target Event Type"
            options={eventTypeOptions}
            placeholder="Select event type..."
            error={errors.event_type?.message}
            {...register('event_type')}
          />

          <TextArea label="Description" error={errors.description?.message} {...register('description')} placeholder="What does this mapping do?" />

          {/* Active Toggle */}
          <div className="flex items-center" style={{ gap: 10 }}>
            <Controller
              control={control}
              name="active"
              render={({ field }) => (
                <button
                  type="button"
                  onClick={() => field.onChange(!field.value)}
                  style={{
                    width: 40,
                    height: 22,
                    borderRadius: 11,
                    border: 'none',
                    cursor: 'pointer',
                    background: field.value ? 'var(--c-accent)' : 'var(--c-border)',
                    position: 'relative',
                    transition: 'background 0.2s',
                  }}
                >
                  <span
                    style={{
                      position: 'absolute',
                      top: 2,
                      left: field.value ? 20 : 2,
                      width: 18,
                      height: 18,
                      borderRadius: '50%',
                      background: '#fff',
                      transition: 'left 0.2s',
                      boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
                    }}
                  />
                </button>
              )}
            />
            <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>
              {isActive ? 'Active' : 'Inactive'}
            </span>
          </div>
        </div>
      </div>

      {/* Field Mappings */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
        }}
      >
        <div className="flex items-center justify-between" style={{ marginBottom: 4 }}>
          <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', margin: 0 }}>
            Field Mappings
          </h3>
          {selectedEvent && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={populateFromEvent}
            >
              <Wand2 style={{ width: 14, height: 14 }} />
              Populate from Event
            </Button>
          )}
        </div>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Map DB2 columns to CT event fields. Transforms are optional expressions applied to the column value.
          {selectedEvent && (
            <span style={{ color: 'var(--c-accent)' }}> Click "Populate from Event" to pre-fill target fields from the {selectedEvent.name} event type.</span>
          )}
        </p>
        {errors.field_mappings?.root && (
          <p style={{ marginBottom: 12, fontSize: 12, color: '#ef4444' }}>{errors.field_mappings.root.message}</p>
        )}

        {/* Header */}
        <div className="flex" style={{ gap: 8, marginBottom: 8 }}>
          <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Source Column</div>
          <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Target Field</div>
          <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Transform</div>
          <div style={{ width: 32 }} />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {fieldMappings.map((field, index) => (
            <div key={field.id} className="flex items-start" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., CARRIER_CODE"
                  error={errors.field_mappings?.[index]?.source_column?.message}
                  {...register(`field_mappings.${index}.source_column`)}
                />
              </div>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., carrier"
                  error={errors.field_mappings?.[index]?.target_field?.message}
                  {...register(`field_mappings.${index}.target_field`)}
                />
              </div>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., float(value)"
                  {...register(`field_mappings.${index}.transform`)}
                />
              </div>
              <button
                type="button"
                onClick={() => fieldMappings.length > 1 && removeFieldMapping(index)}
                disabled={fieldMappings.length <= 1}
                style={{
                  padding: 8,
                  borderRadius: 8,
                  border: 'none',
                  background: 'transparent',
                  cursor: fieldMappings.length <= 1 ? 'default' : 'pointer',
                  color: fieldMappings.length <= 1 ? 'var(--c-border)' : 'var(--c-text-label)',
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
          onClick={() => addFieldMapping({ source_column: '', target_field: '', transform: null })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Field Mapping
        </Button>
      </div>

      {/* Event Lookups */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
          marginTop: 16,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>
          Event Lookups
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Enrich the event with fields from related tables. For each lookup, define the join condition and which columns to include.
        </p>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {lookupFields.map((lookup, lookupIdx) => (
            <div
              key={lookup.id}
              style={{
                background: 'var(--c-bg-subtle)',
                borderRadius: 10,
                border: '1px solid var(--c-border-light)',
                padding: 16,
              }}
            >
              <div className="flex items-center justify-between" style={{ marginBottom: 12 }}>
                <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text)' }}>
                  Lookup {lookupIdx + 1}
                </span>
                <button
                  type="button"
                  onClick={() => removeLookup(lookupIdx)}
                  style={{
                    padding: 4,
                    borderRadius: 6,
                    border: 'none',
                    background: 'transparent',
                    cursor: 'pointer',
                    color: 'var(--c-text-label)',
                  }}
                >
                  <Trash2 style={{ width: 14, height: 14 }} />
                </button>
              </div>

              {/* Schema + Table */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 12 }}>
                <Input
                  label="Lookup Schema"
                  placeholder="e.g., CSNX"
                  error={errors.lookups?.[lookupIdx]?.lookup_schema?.message}
                  {...register(`lookups.${lookupIdx}.lookup_schema`)}
                />
                <Input
                  label="Lookup Table"
                  placeholder="e.g., SHIPMENT_HEADER"
                  error={errors.lookups?.[lookupIdx]?.lookup_table?.message}
                  {...register(`lookups.${lookupIdx}.lookup_table`)}
                />
              </div>

              {/* Join Columns */}
              <div style={{ marginBottom: 12 }}>
                <label style={{ display: 'block', fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: 6 }}>
                  Join Columns
                </label>
                {errors.lookups?.[lookupIdx]?.join_columns?.root && (
                  <p style={{ marginBottom: 6, fontSize: 12, color: '#ef4444' }}>{errors.lookups[lookupIdx].join_columns.root?.message}</p>
                )}
                {(watch(`lookups.${lookupIdx}.join_columns`) || []).map((_: unknown, joinIdx: number) => (
                  <div key={joinIdx} className="flex items-start" style={{ gap: 6, marginBottom: 6 }}>
                    <Input
                      placeholder="Source column"
                      error={errors.lookups?.[lookupIdx]?.join_columns?.[joinIdx]?.source_column?.message}
                      {...register(`lookups.${lookupIdx}.join_columns.${joinIdx}.source_column`)}
                    />
                    <span style={{ color: 'var(--c-text-label)', fontSize: 12, paddingTop: 8, flexShrink: 0 }}>=</span>
                    <Input
                      placeholder="Lookup column"
                      error={errors.lookups?.[lookupIdx]?.join_columns?.[joinIdx]?.lookup_column?.message}
                      {...register(`lookups.${lookupIdx}.join_columns.${joinIdx}.lookup_column`)}
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const current = watch(`lookups.${lookupIdx}.join_columns`) || [];
                        if (current.length > 1) {
                          setValue(`lookups.${lookupIdx}.join_columns`, current.filter((_: unknown, i: number) => i !== joinIdx));
                        }
                      }}
                      disabled={(watch(`lookups.${lookupIdx}.join_columns`) || []).length <= 1}
                      style={{ padding: 6, borderRadius: 6, border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)', marginTop: 2 }}
                    >
                      <X style={{ width: 14, height: 14 }} />
                    </button>
                  </div>
                ))}
                <Button
                  type="button" variant="ghost" size="sm"
                  onClick={() => {
                    const current = watch(`lookups.${lookupIdx}.join_columns`) || [];
                    setValue(`lookups.${lookupIdx}.join_columns`, [...current, { source_column: '', lookup_column: '' }]);
                  }}
                >
                  <Plus style={{ width: 12, height: 12 }} /> Add Join Column
                </Button>
              </div>

              {/* Lookup Field Mappings */}
              <div>
                <label style={{ display: 'block', fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: 6 }}>
                  Fields to Include
                </label>
                {errors.lookups?.[lookupIdx]?.field_mappings?.root && (
                  <p style={{ marginBottom: 6, fontSize: 12, color: '#ef4444' }}>{errors.lookups[lookupIdx].field_mappings.root?.message}</p>
                )}
                {(watch(`lookups.${lookupIdx}.field_mappings`) || []).map((_: unknown, fmIdx: number) => (
                  <div key={fmIdx} className="flex items-start" style={{ gap: 6, marginBottom: 6 }}>
                    <Input
                      placeholder="Lookup column"
                      error={errors.lookups?.[lookupIdx]?.field_mappings?.[fmIdx]?.lookup_column?.message}
                      {...register(`lookups.${lookupIdx}.field_mappings.${fmIdx}.lookup_column`)}
                    />
                    <Input
                      placeholder="Target field"
                      error={errors.lookups?.[lookupIdx]?.field_mappings?.[fmIdx]?.target_field?.message}
                      {...register(`lookups.${lookupIdx}.field_mappings.${fmIdx}.target_field`)}
                    />
                    <Input
                      placeholder="Transform (optional)"
                      {...register(`lookups.${lookupIdx}.field_mappings.${fmIdx}.transform`)}
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const current = watch(`lookups.${lookupIdx}.field_mappings`) || [];
                        if (current.length > 1) {
                          setValue(`lookups.${lookupIdx}.field_mappings`, current.filter((_: unknown, i: number) => i !== fmIdx));
                        }
                      }}
                      disabled={(watch(`lookups.${lookupIdx}.field_mappings`) || []).length <= 1}
                      style={{ padding: 6, borderRadius: 6, border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)', marginTop: 2 }}
                    >
                      <X style={{ width: 14, height: 14 }} />
                    </button>
                  </div>
                ))}
                <Button
                  type="button" variant="ghost" size="sm"
                  onClick={() => {
                    const current = watch(`lookups.${lookupIdx}.field_mappings`) || [];
                    setValue(`lookups.${lookupIdx}.field_mappings`, [...current, { lookup_column: '', target_field: '', transform: null }]);
                  }}
                >
                  <Plus style={{ width: 12, height: 12 }} /> Add Field
                </Button>
              </div>
            </div>
          ))}
        </div>

        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => addLookup({
            lookup_schema: 'CSNX',
            lookup_table: '',
            join_columns: [{ source_column: '', lookup_column: '' }],
            field_mappings: [{ lookup_column: '', target_field: '', transform: null }],
          })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Lookup
        </Button>
      </div>

      {/* Computed Fields */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
          marginTop: 16,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>
          Computed Fields
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Derive event fields from expressions over multiple source columns. Reference columns by name
          (e.g., <code style={{ fontSize: 11, background: 'var(--c-bg-subtle)', padding: '1px 4px', borderRadius: 4 }}>ORIGIN_LOC + {"' -> '"} + DEST_LOC</code>).
        </p>

        {computedFields.length > 0 && (
          <div className="flex" style={{ gap: 8, marginBottom: 8 }}>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Target Field</div>
            <div style={{ flex: 2, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Expression</div>
            <div style={{ width: 32 }} />
          </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {computedFields.map((field, index) => {
            // IMPORTANT: register exactly once per render per field. If we call register()
            // again inside the ref callback, the unmount-time ref(null) call re-registers
            // the just-removed field and useFieldArray.remove() leaves a sparse hole.
            const expressionReg = register(`computed_fields.${index}.expression`, {
              onChange: (e) => {
                const target = e.target as HTMLTextAreaElement;
                target.style.height = 'auto';
                target.style.height = target.scrollHeight + 'px';
              },
            });
            return (
              <div key={field.id} className="flex items-start" style={{ gap: 8 }}>
                <div style={{ flex: 1 }}>
                  <Input
                    placeholder="e.g., route"
                    error={errors.computed_fields?.[index]?.target_field?.message}
                    {...register(`computed_fields.${index}.target_field`)}
                  />
                </div>
                <div style={{ flex: 2, minWidth: 0 }}>
                  <TextArea
                    placeholder="e.g., ORIGIN_LOC + ' -> ' + DEST_LOC"
                    error={errors.computed_fields?.[index]?.expression?.message}
                    {...expressionReg}
                    rows={1}
                    ref={(el) => {
                      expressionReg.ref(el);
                      if (el) {
                        el.style.height = 'auto';
                        el.style.height = el.scrollHeight + 'px';
                      }
                    }}
                    style={{ display: 'block', width: '100%', padding: '8px 12px', borderRadius: 8, border: '1.5px solid var(--c-border)', background: 'var(--c-bg-input)', color: 'var(--c-text)', outline: 'none', transition: 'border-color 0.15s', fontFamily: 'monospace', fontSize: 12, resize: 'none', overflow: 'hidden', wordBreak: 'break-all' }}
                  />
                </div>
                <button
                  type="button"
                  onClick={() => removeComputedField(index)}
                  style={{
                    padding: 8,
                    borderRadius: 8,
                    border: 'none',
                    background: 'transparent',
                    cursor: 'pointer',
                    color: 'var(--c-text-label)',
                    marginTop: 1,
                  }}
                >
                  <X style={{ width: 16, height: 16 }} />
                </button>
              </div>
            );
          })}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => addComputedField({ target_field: '', expression: '' })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Computed Field
        </Button>
      </div>

      {/* Event Filters */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
          marginTop: 16,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>
          Event Filters
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Control when events are emitted. Both filters are optional.
        </p>

        {/* Row Filter */}
        <div style={{ marginBottom: 16 }}>
          <TextArea
            label="Row Filter"
            placeholder="e.g., STATUS == 'COMPLETED' or REGION in ('EU', 'NA')"
            error={errors.row_filter?.message}
            {...register('row_filter')}
            rows={2}
            style={{ fontFamily: 'monospace', fontSize: 12 }}
          />
          <p style={{ marginTop: 4, fontSize: 11, color: 'var(--c-text-label)' }}>
            Leave empty to include all rows. Reference column names directly in the expression.
          </p>
        </div>

        {/* Trigger Condition */}
        <div style={{ marginBottom: 16 }}>
          <label style={{ display: 'block', fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: 8 }}>
            Trigger Condition
          </label>
          <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
            Only fire when a specific column transitions between values. Leave all empty to fire on every matching change.
          </p>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
            <Input
              label="Trigger Field"
              placeholder="e.g., STATUS"
              error={errors.trigger_field?.message}
              {...register('trigger_field')}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
            <Input
              label="From Value"
              placeholder="e.g., Open"
              error={errors.trigger_from?.message}
              {...register('trigger_from')}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
            <Input
              label="To Value"
              placeholder="e.g., Closed"
              error={errors.trigger_to?.message}
              {...register('trigger_to')}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
          </div>
        </div>

        {/* Change Columns */}
        <label style={{ display: 'block', fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: 8 }}>
          Change Columns (UPDATE only)
        </label>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {changeColumnFields.map((field, index) => (
            <div key={field.id} className="flex items-center" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., SHIPMENT_STATUS"
                  {...register(`change_columns.${index}`)}
                />
              </div>
              <button
                type="button"
                onClick={() => removeChangeColumn(index)}
                style={{
                  padding: 8,
                  borderRadius: 8,
                  border: 'none',
                  background: 'transparent',
                  cursor: 'pointer',
                  color: 'var(--c-text-label)',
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
          onClick={() => addChangeColumn('' as never)}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Column
        </Button>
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
          {isEditing ? 'Update Mapping' : 'Create Mapping'}
        </Button>
      </div>
    </form>
  );
}
