import { useForm, useFieldArray, Controller } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { cdcMappingSchema, type CDCMappingFormValues } from '../../lib/schemas/cdcMapping';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { Plus, X } from 'lucide-react';
import { useEvents } from '../../hooks/useEvents';
import type { CDCMapping, CDCOperation } from '../../types/cdcMapping';

interface CDCMappingFormProps {
  defaultValues?: CDCMapping;
  isEditing?: boolean;
  onSubmit: (data: CDCMappingFormValues) => void;
  loading?: boolean;
}

const ALL_OPERATIONS: CDCOperation[] = ['INSERT', 'UPDATE', 'DELETE'];

export function CDCMappingForm({ defaultValues, isEditing, onSubmit, loading }: CDCMappingFormProps) {
  const { data: eventsData } = useEvents();
  const eventTypes = eventsData?.data ?? [];
  const eventTypeOptions = eventTypes.map((e) => ({ value: e.name, label: e.name }));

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
          active: defaultValues.active,
          description: defaultValues.description,
        }
      : {
          name: '', source_table: '', source_schema: 'CSNX', operations: [],
          event_type: '', field_mappings: [{ source_column: '', target_field: '', transform: null }],
          active: true, description: '',
        },
  });

  const { fields: fieldMappings, append: addFieldMapping, remove: removeFieldMapping } = useFieldArray({
    control,
    name: 'field_mappings',
  });

  const selectedOps = watch('operations') || [];
  const isActive = watch('active');

  function toggleOperation(op: CDCOperation) {
    const current = selectedOps;
    if (current.includes(op)) {
      setValue('operations', current.filter((o) => o !== op));
    } else {
      setValue('operations', [...current, op]);
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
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
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>
          Field Mappings
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 }}>
          Map DB2 columns to CT event fields. Transforms are optional expressions applied to the column value.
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
