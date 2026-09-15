import { useForm, useFieldArray } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { accumulatorSchema, type AccumulatorFormValues } from '../../lib/schemas/accumulator';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X } from 'lucide-react';
import { ACCUMULATOR_TYPES } from '../../lib/constants';
import type { Accumulator } from '../../types/accumulator';

interface AccumulatorFormProps {
  defaultValues?: Accumulator;
  isEditing?: boolean;
  onSubmit: (data: AccumulatorFormValues) => void;
  loading?: boolean;
}

const typeOptions = ACCUMULATOR_TYPES.map((t) => ({ value: t, label: t }));

export function AccumulatorForm({ defaultValues, isEditing, onSubmit, loading }: AccumulatorFormProps) {
  const { register, control, handleSubmit, formState: { errors } } = useForm<AccumulatorFormValues>({
    resolver: zodResolver(accumulatorSchema),
    defaultValues: defaultValues
      ? {
          id: defaultValues.id,
          display_name: defaultValues.display_name,
          type: defaultValues.type,
          event_sources: defaultValues.event_sources.length > 0
            ? defaultValues.event_sources
            : [],
          filter: defaultValues.filter,
          group_by: defaultValues.group_by.length > 0
            ? defaultValues.group_by
            : [],
        }
      : { id: '', display_name: '', type: 'COUNT', event_sources: [], filter: '', group_by: [] },
  });

  const { fields: eventSourceFields, append: appendEventSource, remove: removeEventSource } = useFieldArray({
    control,
    name: 'event_sources',
  });

  const { fields: groupByFields, append: appendGroupBy, remove: removeGroupBy } = useFieldArray({
    control,
    // @ts-expect-error -- useFieldArray expects objects but we need string array; we use a workaround
    name: 'group_by',
  });

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      {/* Measure Details */}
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
          Measure Details
        </h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input
            label="ID"
            error={errors.id?.message}
            {...register('id')}
            placeholder="e.g., total_deliveries"
            disabled={isEditing}
            style={isEditing ? { opacity: 0.6 } : undefined}
          />
          <Input label="Display Name" error={errors.display_name?.message} {...register('display_name')} placeholder="e.g., Total Deliveries" />
          <Select label="Type" options={typeOptions} error={errors.type?.message} {...register('type')} />
          <TextArea
            label="Row filter (optional) — ClickHouse predicate over fields shared by the event sources"
            error={errors.filter?.message}
            {...register('filter')}
            placeholder="e.g., warehouse = '110' AND pick_qty > 0   (=, !=, <, <=, >, >=, IN (...), AND, OR, NOT)"
            rows={2}
          />
        </div>
      </div>

      {/* Event Sources */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
          marginBottom: 16,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>
          Event Sources
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Define which event types feed this measure and which field to aggregate from each.
        </p>

        {eventSourceFields.length > 0 && (
          <div className="flex" style={{ gap: 8, marginBottom: 8 }}>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Event Type</div>
            <div style={{ flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Field</div>
            <div style={{ width: 32 }} />
          </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {eventSourceFields.map((field, index) => (
            <div key={field.id} className="flex items-center" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., pick"
                  error={errors.event_sources?.[index]?.event_type?.message}
                  {...register(`event_sources.${index}.event_type`)}
                />
              </div>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., pick_qty"
                  error={errors.event_sources?.[index]?.field?.message}
                  {...register(`event_sources.${index}.field`)}
                />
              </div>
              <button
                type="button"
                onClick={() => removeEventSource(index)}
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
          onClick={() => appendEventSource({ event_type: '', field: '' })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Event Source
        </Button>
      </div>

      {/* Dimensions */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 }}>
          Dimensions (Group By)
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          Define the fields this measure can be broken down by (the Atlas group-by options).
        </p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {groupByFields.map((field, index) => (
            <div key={field.id} className="flex items-center" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input
                  placeholder="e.g., carrier"
                  {...register(`group_by.${index}`)}
                />
              </div>
              <button
                type="button"
                onClick={() => removeGroupBy(index)}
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
          onClick={() => appendGroupBy('' as never)}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Dimension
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
          {isEditing ? 'Update Measure' : 'Create Measure'}
        </Button>
      </div>
    </form>
  );
}
