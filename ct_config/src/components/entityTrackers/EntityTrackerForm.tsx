import { useForm, useFieldArray, Controller, type FieldErrors } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { entityTrackerSchema, type EntityTrackerFormValues } from '../../lib/schemas/entityTracker';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X } from 'lucide-react';
import { useEvents } from '../../hooks/useEvents';
import { useNotificationStore } from '../../store/notifications';
import type { EntityTracker } from '../../types/entityTracker';

interface EntityTrackerFormProps {
  defaultValues?: EntityTracker;
  isEditing?: boolean;
  onSubmit: (data: EntityTrackerFormValues) => void;
  loading?: boolean;
}

const COLUMN_TYPE_OPTIONS = [
  { value: 'string', label: 'String' },
  { value: 'integer', label: 'Integer' },
  { value: 'decimal', label: 'Decimal' },
  { value: 'timestamp', label: 'Timestamp' },
  { value: 'boolean', label: 'Boolean' },
];

const OP_OPTIONS = [
  { value: 'set', label: 'set' },
  { value: 'set_first', label: 'set_first (first write only)' },
  { value: 'increment', label: 'increment' },
  { value: 'max', label: 'max' },
  { value: 'min', label: 'min' },
];

const SOURCE_KIND_OPTIONS = [
  { value: 'literal', label: 'literal' },
  { value: 'event_field', label: 'event_field' },
  { value: 'event_timestamp', label: 'event_timestamp' },
];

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

export function EntityTrackerForm({ defaultValues: rawDefaults, isEditing, onSubmit, loading }: EntityTrackerFormProps) {
  const { data: eventsData } = useEvents();
  const eventTypes = eventsData?.data ?? [];
  const eventTypeOptions = eventTypes.map((e) => ({ value: e.name, label: e.name }));

  const addNotification = useNotificationStore((s) => s.addNotification);

  const defaultValues: EntityTrackerFormValues | undefined = rawDefaults
    ? {
        name: rawDefaults.name,
        entity_type: rawDefaults.entity_type,
        key_field: rawDefaults.key_field ?? '',
        key_fields: (rawDefaults.key_fields && rawDefaults.key_fields.length > 0)
          ? [...rawDefaults.key_fields]
          : (rawDefaults.key_field ? [rawDefaults.key_field] : ['']),
        key_separator: rawDefaults.key_separator || ':',
        group_by: rawDefaults.group_by ?? [],
        lifecycle_events: (rawDefaults.lifecycle_events ?? []).map((le) => ({
          name: le.name,
          event_type: le.event_type,
          timestamp_field: le.timestamp_field ?? 'timestamp',
        })),
        timing_metrics: (rawDefaults.timing_metrics ?? []).map((tm) => ({
          name: tm.name,
          from_event: tm.from_event,
          to_event: tm.to_event,
          unit: tm.unit,
        })),
        output_event_type: rawDefaults.output_event_type ?? '',
        columns: (rawDefaults.columns ?? []).map((c) => ({
          name: c.name,
          type: c.type,
          description: c.description ?? '',
          rules: c.rules ?? [],
        })),
        active: rawDefaults.active,
        description: rawDefaults.description,
      }
    : undefined;

  const { register, control, handleSubmit, watch, formState: { errors } } = useForm<EntityTrackerFormValues>({
    resolver: zodResolver(entityTrackerSchema),
    defaultValues: defaultValues ?? {
      name: '',
      entity_type: '',
      key_field: '',
      key_fields: [''],
      key_separator: ':',
      group_by: [],
      lifecycle_events: [],
      timing_metrics: [],
      output_event_type: '',
      columns: [],
      active: true,
      description: '',
    },
  });

  const { fields: keyFieldRows, append: appendKeyField, remove: removeKeyField } = useFieldArray({
    control,
    // useFieldArray expects objects but we use a string-array workaround
    // @ts-expect-error - string-array field array
    name: 'key_fields',
  });

  const { fields: columnFields, append: appendColumn, remove: removeColumn } = useFieldArray({
    control,
    name: 'columns',
  });

  function handleInvalid(errs: FieldErrors<EntityTrackerFormValues>) {
    console.warn('EntityTrackerForm validation failed:', errs);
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
    const firstPath = flat[0]?.path;
    if (firstPath && firstPath !== '(form)') {
      const el = document.querySelector<HTMLElement>(`[name="${CSS.escape(firstPath)}"]`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        el.focus({ preventScroll: true });
      }
    }
  }

  const isActive = watch('active');

  return (
    <form onSubmit={handleSubmit(onSubmit, handleInvalid)}>
      {/* Tracker Details */}
      <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24, marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 }}>
          Entity Details
        </h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input label="Name" error={errors.name?.message} {...register('name')} placeholder="e.g., Order" />
          <Input label="Entity Type" error={errors.entity_type?.message} {...register('entity_type')} placeholder="e.g., order" />

          <div>
            <label style={{ display: 'block', fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: 6 }}>
              Key Fields
            </label>
            <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 8 }}>
              One or more dotted paths into the event payload (e.g. <code style={{ fontSize: 11, background: 'var(--c-bg-subtle)', padding: '1px 4px', borderRadius: 4 }}>data.order_id</code>). When more than one is given, the resolved values are joined with the separator below to form the entity key.
            </p>
            {(errors.key_fields as { message?: string } | undefined)?.message && (
              <p style={{ marginBottom: 6, fontSize: 12, color: '#ef4444' }}>{(errors.key_fields as { message?: string }).message}</p>
            )}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {keyFieldRows.map((kf, idx) => (
                <div key={kf.id} className="flex items-start" style={{ gap: 6 }}>
                  <div style={{ flex: 1 }}>
                    <Input
                      placeholder="e.g., data.order_id"
                      error={(errors.key_fields as Array<{ message?: string }> | undefined)?.[idx]?.message}
                      {...register(`key_fields.${idx}` as const)}
                      style={{ fontFamily: 'monospace', fontSize: 12 }}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => keyFieldRows.length > 1 && removeKeyField(idx)}
                    disabled={keyFieldRows.length <= 1}
                    style={{
                      padding: 8, borderRadius: 8, border: 'none', background: 'transparent',
                      cursor: keyFieldRows.length <= 1 ? 'default' : 'pointer',
                      color: keyFieldRows.length <= 1 ? 'var(--c-border)' : 'var(--c-text-label)',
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
              // @ts-expect-error - string field array append
              onClick={() => appendKeyField('')}
              style={{ marginTop: 8 }}
            >
              <Plus style={{ width: 14, height: 14 }} />
              Add Key Field
            </Button>
          </div>

          <Input
            label="Key Separator"
            error={errors.key_separator?.message}
            {...register('key_separator')}
            placeholder=":"
            style={{ fontFamily: 'monospace', fontSize: 12, maxWidth: 120 }}
          />
          <TextArea label="Description" error={errors.description?.message} {...register('description')} placeholder="What does this entity represent?" />

          <div className="flex items-center" style={{ gap: 10 }}>
            <Controller
              control={control}
              name="active"
              render={({ field }) => (
                <button
                  type="button"
                  onClick={() => field.onChange(!field.value)}
                  style={{
                    width: 40, height: 22, borderRadius: 11, border: 'none', cursor: 'pointer',
                    background: field.value ? 'var(--c-accent)' : 'var(--c-border)',
                    position: 'relative', transition: 'background 0.2s',
                  }}
                >
                  <span style={{
                    position: 'absolute', top: 2, left: field.value ? 20 : 2,
                    width: 18, height: 18, borderRadius: '50%', background: '#fff',
                    transition: 'left 0.2s', boxShadow: '0 1px 3px rgba(0,0,0,0.2)',
                  }} />
                </button>
              )}
            />
            <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>
              {isActive ? 'Active' : 'Inactive'}
            </span>
          </div>
        </div>
      </div>

      {/* Columns */}
      <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24, marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>Columns</h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Define mutable fields on this entity and the rules that update them as events arrive.
        </p>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {columnFields.map((col, colIdx) => (
            <div
              key={col.id}
              style={{
                background: 'var(--c-bg-subtle)',
                borderRadius: 10,
                border: '1px solid var(--c-border-light)',
                padding: 16,
              }}
            >
              <div className="flex items-start" style={{ gap: 8, marginBottom: 12 }}>
                <div style={{ flex: 2 }}>
                  <Input
                    placeholder="column name"
                    error={errors.columns?.[colIdx]?.name?.message}
                    {...register(`columns.${colIdx}.name`)}
                    style={{ fontFamily: 'monospace', fontSize: 12 }}
                  />
                </div>
                <div style={{ flex: 1 }}>
                  <Select
                    options={COLUMN_TYPE_OPTIONS}
                    error={errors.columns?.[colIdx]?.type?.message}
                    {...register(`columns.${colIdx}.type`)}
                  />
                </div>
                <button
                  type="button"
                  onClick={() => removeColumn(colIdx)}
                  style={{
                    padding: 8, borderRadius: 8, border: 'none', background: 'transparent',
                    cursor: 'pointer', color: 'var(--c-text-label)',
                  }}
                >
                  <X style={{ width: 16, height: 16 }} />
                </button>
              </div>

              <RulesEditor
                colIdx={colIdx}
                control={control}
                register={register}
                watch={watch}
                eventTypeOptions={eventTypeOptions}
                errors={errors}
              />
            </div>
          ))}
        </div>

        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => appendColumn({ name: '', type: 'string', description: '', rules: [] })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Column
        </Button>
      </div>

      {/* Submit */}
      <div style={{ position: 'sticky', bottom: 0, background: 'var(--c-bg)', paddingTop: 16, marginTop: 16 }}>
        <Button type="submit" loading={loading} style={{ width: '100%' }}>
          {isEditing ? 'Update Entity' : 'Create Entity'}
        </Button>
      </div>
    </form>
  );
}

// Sub-component: rules editor for one column. Uses its own useFieldArray on `columns.${colIdx}.rules`.
function RulesEditor(props: {
  colIdx: number;
  control: ReturnType<typeof useForm<EntityTrackerFormValues>>['control'];
  register: ReturnType<typeof useForm<EntityTrackerFormValues>>['register'];
  watch: ReturnType<typeof useForm<EntityTrackerFormValues>>['watch'];
  eventTypeOptions: { value: string; label: string }[];
  errors: FieldErrors<EntityTrackerFormValues>;
}) {
  const { colIdx, control, register, watch, eventTypeOptions, errors } = props;
  const { fields: ruleFields, append: appendRule, remove: removeRule } = useFieldArray({
    control,
    name: `columns.${colIdx}.rules`,
  });

  return (
    <div>
      <label style={{ display: 'block', fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: 8 }}>
        Update Rules
      </label>

      {ruleFields.map((rule, ruleIdx) => {
        const sourceKind = watch(`columns.${colIdx}.rules.${ruleIdx}.source.kind`);
        return (
          <div key={rule.id} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 1fr 32px', gap: 6, marginBottom: 8 }}>
            <Select
              options={eventTypeOptions}
              placeholder="event type"
              error={errors.columns?.[colIdx]?.rules?.[ruleIdx]?.event_type?.message}
              {...register(`columns.${colIdx}.rules.${ruleIdx}.event_type`)}
            />
            <Select
              options={OP_OPTIONS}
              error={errors.columns?.[colIdx]?.rules?.[ruleIdx]?.op?.message}
              {...register(`columns.${colIdx}.rules.${ruleIdx}.op`)}
            />
            <Select
              options={SOURCE_KIND_OPTIONS}
              error={errors.columns?.[colIdx]?.rules?.[ruleIdx]?.source?.kind?.message}
              {...register(`columns.${colIdx}.rules.${ruleIdx}.source.kind`)}
            />
            {sourceKind === 'literal' && (
              <Input
                placeholder="literal value"
                error={errors.columns?.[colIdx]?.rules?.[ruleIdx]?.source?.value?.message as string | undefined}
                {...register(`columns.${colIdx}.rules.${ruleIdx}.source.value`)}
                style={{ fontFamily: 'monospace', fontSize: 12 }}
              />
            )}
            {sourceKind === 'event_field' && (
              <Input
                placeholder="data.field_name"
                error={errors.columns?.[colIdx]?.rules?.[ruleIdx]?.source?.field?.message}
                {...register(`columns.${colIdx}.rules.${ruleIdx}.source.field`)}
                style={{ fontFamily: 'monospace', fontSize: 12 }}
              />
            )}
            {sourceKind === 'event_timestamp' && (
              <Input value="(uses event.timestamp)" disabled style={{ fontFamily: 'monospace', fontSize: 12, opacity: 0.7 }} />
            )}
            <button
              type="button"
              onClick={() => removeRule(ruleIdx)}
              style={{ padding: 6, borderRadius: 6, border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)' }}
            >
              <X style={{ width: 14, height: 14 }} />
            </button>
          </div>
        );
      })}

      <Button
        type="button" variant="ghost" size="sm"
        onClick={() => appendRule({ event_type: '', op: 'set', source: { kind: 'literal', value: '' } })}
      >
        <Plus style={{ width: 12, height: 12 }} /> Add Rule
      </Button>
    </div>
  );
}
