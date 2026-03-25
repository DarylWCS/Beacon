import { useForm, useFieldArray } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { eventTypeSchema, type EventTypeFormValues } from '../../lib/schemas/event';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X } from 'lucide-react';
import { EVENT_FIELD_TYPES } from '../../lib/constants';
import type { EventType } from '../../types/event';

interface EventFormProps {
  defaultValues?: EventType;
  isEditing?: boolean;
  onSubmit: (data: EventTypeFormValues) => void;
  loading?: boolean;
}

const fieldTypeOptions = EVENT_FIELD_TYPES.map((t) => ({ value: t, label: t }));

export function EventForm({ defaultValues, isEditing, onSubmit, loading }: EventFormProps) {
  const { register, control, handleSubmit, formState: { errors } } = useForm<EventTypeFormValues>({
    resolver: zodResolver(eventTypeSchema),
    defaultValues: defaultValues
      ? { name: defaultValues.name, description: defaultValues.description, fields: defaultValues.fields }
      : { name: '', description: '', fields: [{ name: '', type: 'string' }] },
  });

  const { fields, append, remove } = useFieldArray({ control, name: 'fields' });

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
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
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 }}>
          Fields
        </h3>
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
