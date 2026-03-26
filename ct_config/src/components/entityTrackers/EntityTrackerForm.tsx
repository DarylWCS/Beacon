import { useForm, useFieldArray, Controller } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { entityTrackerSchema, type EntityTrackerFormValues } from '../../lib/schemas/entityTracker';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X } from 'lucide-react';
import { useEvents } from '../../hooks/useEvents';
import type { EntityTracker } from '../../types/entityTracker';

interface EntityTrackerFormProps {
  defaultValues?: EntityTracker;
  isEditing?: boolean;
  onSubmit: (data: EntityTrackerFormValues) => void;
  loading?: boolean;
}

const unitOptions = [
  { value: 'minutes', label: 'Minutes' },
  { value: 'hours', label: 'Hours' },
  { value: 'days', label: 'Days' },
];

export function EntityTrackerForm({ defaultValues: rawDefaults, isEditing, onSubmit, loading }: EntityTrackerFormProps) {
  const { data: eventsData } = useEvents();
  const eventTypes = eventsData?.data ?? [];
  const eventTypeOptions = eventTypes.map((e) => ({ value: e.name, label: e.name }));

  const defaultValues = rawDefaults ? {
    ...rawDefaults,
    lifecycle_events: rawDefaults.lifecycle_events ?? [],
    timing_metrics: rawDefaults.timing_metrics ?? [],
    group_by: rawDefaults.group_by ?? [],
  } : undefined;

  const { register, control, handleSubmit, watch, formState: { errors } } = useForm<EntityTrackerFormValues>({
    resolver: zodResolver(entityTrackerSchema),
    defaultValues: defaultValues
      ? {
          name: defaultValues.name,
          entity_type: defaultValues.entity_type,
          key_field: defaultValues.key_field,
          group_by: defaultValues.group_by,
          lifecycle_events: defaultValues.lifecycle_events.map((le) => ({
            name: le.name,
            event_type: le.event_type,
            timestamp_field: le.timestamp_field || 'timestamp',
          })),
          timing_metrics: defaultValues.timing_metrics.map((tm) => ({
            name: tm.name,
            from_event: tm.from_event,
            to_event: tm.to_event,
            unit: tm.unit || 'hours',
          })),
          output_event_type: defaultValues.output_event_type,
          active: defaultValues.active,
          description: defaultValues.description,
        }
      : {
          name: '', entity_type: '', key_field: '', group_by: [],
          lifecycle_events: [{ name: '', event_type: '', timestamp_field: 'timestamp' }],
          timing_metrics: [],
          output_event_type: '', active: true, description: '',
        },
  });

  const { fields: lifecycleFields, append: addLifecycle, remove: removeLifecycle } = useFieldArray({
    control, name: 'lifecycle_events',
  });

  const { fields: timingFields, append: addTiming, remove: removeTiming } = useFieldArray({
    control, name: 'timing_metrics',
  });

  const { fields: groupByFields, append: addGroupBy, remove: removeGroupBy } = useFieldArray({
    control,
    // @ts-expect-error -- string array workaround
    name: 'group_by',
  });

  const isActive = watch('active');
  const lifecycleEvents = watch('lifecycle_events') || [];
  const lifecycleEventOptions = lifecycleEvents
    .filter((le) => le.name)
    .map((le) => ({ value: le.name, label: le.name }));

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      {/* Tracker Details */}
      <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24, marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 }}>Tracker Details</h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input label="Name" error={errors.name?.message} {...register('name')} placeholder="e.g., Pallet Tracker" />
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Input label="Entity Type" error={errors.entity_type?.message} {...register('entity_type')} placeholder="e.g., pallet" />
            <Input label="Key Field" error={errors.key_field?.message} {...register('key_field')} placeholder="e.g., pallet_id" />
          </div>
          <Input label="Output Event Type" error={errors.output_event_type?.message} {...register('output_event_type')} placeholder="e.g., pallet_timing" />
          <TextArea label="Description" error={errors.description?.message} {...register('description')} placeholder="What does this tracker measure?" />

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
            <span style={{ fontSize: 13, color: 'var(--c-text-secondary)' }}>{isActive ? 'Active' : 'Inactive'}</span>
          </div>
        </div>
      </div>

      {/* Group By */}
      <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24, marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>Dimensions (Group By)</h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          Optional fields to carry through to timing events (e.g., warehouse, region).
        </p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {groupByFields.map((field, index) => (
            <div key={field.id} className="flex items-center" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input placeholder="e.g., warehouse" {...register(`group_by.${index}`)} />
              </div>
              <button type="button" onClick={() => removeGroupBy(index)} style={{ padding: 8, borderRadius: 8, border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)' }}>
                <X style={{ width: 16, height: 16 }} />
              </button>
            </div>
          ))}
        </div>
        <Button type="button" variant="ghost" size="sm" onClick={() => addGroupBy('' as never)} style={{ marginTop: 12 }}>
          <Plus style={{ width: 14, height: 14 }} /> Add Dimension
        </Button>
      </div>

      {/* Lifecycle Events */}
      <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24, marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>Lifecycle Events</h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          Define the events in this entity's lifecycle. Each maps a lifecycle stage name to the CT event type that triggers it.
        </p>
        {errors.lifecycle_events?.root && (
          <p style={{ marginBottom: 12, fontSize: 12, color: '#ef4444' }}>{errors.lifecycle_events.root.message}</p>
        )}

        {lifecycleFields.length > 0 && (
          <div className="flex" style={{ gap: 8, marginBottom: 8 }}>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Stage Name</div>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Event Type</div>
            <div style={{ width: 140, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Timestamp Field</div>
            <div style={{ width: 32 }} />
          </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {lifecycleFields.map((field, index) => (
            <div key={field.id} className="flex items-start" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input placeholder="e.g., received" error={errors.lifecycle_events?.[index]?.name?.message} {...register(`lifecycle_events.${index}.name`)} />
              </div>
              <div style={{ flex: 1 }}>
                <Select options={eventTypeOptions} placeholder="Select event type..." error={errors.lifecycle_events?.[index]?.event_type?.message} {...register(`lifecycle_events.${index}.event_type`)} />
              </div>
              <div style={{ width: 140 }}>
                <Input placeholder="timestamp" {...register(`lifecycle_events.${index}.timestamp_field`)} />
              </div>
              <button
                type="button"
                onClick={() => lifecycleFields.length > 1 && removeLifecycle(index)}
                disabled={lifecycleFields.length <= 1}
                style={{ padding: 8, borderRadius: 8, border: 'none', background: 'transparent', cursor: lifecycleFields.length <= 1 ? 'default' : 'pointer', color: lifecycleFields.length <= 1 ? 'var(--c-border)' : 'var(--c-text-label)', marginTop: 1 }}
              >
                <X style={{ width: 16, height: 16 }} />
              </button>
            </div>
          ))}
        </div>
        <Button type="button" variant="ghost" size="sm" onClick={() => addLifecycle({ name: '', event_type: '', timestamp_field: 'timestamp' })} style={{ marginTop: 12 }}>
          <Plus style={{ width: 14, height: 14 }} /> Add Lifecycle Event
        </Button>
      </div>

      {/* Timing Metrics */}
      <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24 }}>
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>Timing Metrics</h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          Compute the duration between lifecycle events. When the "to" event fires, the timing value is emitted as a synthetic event.
        </p>

        {timingFields.length > 0 && (
          <div className="flex" style={{ gap: 8, marginBottom: 8 }}>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Metric Name</div>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>From Event</div>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>To Event</div>
            <div style={{ width: 120, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Unit</div>
            <div style={{ width: 32 }} />
          </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {timingFields.map((field, index) => (
            <div key={field.id} className="flex items-start" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input placeholder="e.g., dwell_time" error={errors.timing_metrics?.[index]?.name?.message} {...register(`timing_metrics.${index}.name`)} />
              </div>
              <div style={{ flex: 1 }}>
                <Select options={lifecycleEventOptions} placeholder="From..." error={errors.timing_metrics?.[index]?.from_event?.message} {...register(`timing_metrics.${index}.from_event`)} />
              </div>
              <div style={{ flex: 1 }}>
                <Select options={lifecycleEventOptions} placeholder="To..." error={errors.timing_metrics?.[index]?.to_event?.message} {...register(`timing_metrics.${index}.to_event`)} />
              </div>
              <div style={{ width: 120 }}>
                <Select options={unitOptions} {...register(`timing_metrics.${index}.unit`)} />
              </div>
              <button type="button" onClick={() => removeTiming(index)} style={{ padding: 8, borderRadius: 8, border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--c-text-label)', marginTop: 1 }}>
                <X style={{ width: 16, height: 16 }} />
              </button>
            </div>
          ))}
        </div>
        <Button type="button" variant="ghost" size="sm" onClick={() => addTiming({ name: '', from_event: '', to_event: '', unit: 'hours' })} style={{ marginTop: 12 }}>
          <Plus style={{ width: 14, height: 14 }} /> Add Timing Metric
        </Button>
      </div>

      {/* Submit */}
      <div style={{ position: 'sticky', bottom: 0, background: 'var(--c-bg)', paddingTop: 16, marginTop: 16 }}>
        <Button type="submit" loading={loading} style={{ width: '100%' }}>
          {isEditing ? 'Update Entity Tracker' : 'Create Entity Tracker'}
        </Button>
      </div>
    </form>
  );
}
