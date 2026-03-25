import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { tagSchema, type TagFormValues } from '../../lib/schemas/tag';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Button } from '../common/Button';
import { TAG_COLORS } from '../../lib/constants';
import { Check } from 'lucide-react';
import type { Tag } from '../../types/tag';

interface TagFormProps {
  defaultValues?: Tag;
  isEditing?: boolean;
  onSubmit: (data: TagFormValues) => void;
  loading?: boolean;
}

export function TagForm({ defaultValues, isEditing, onSubmit, loading }: TagFormProps) {
  const { register, handleSubmit, watch, setValue, formState: { errors } } = useForm<TagFormValues>({
    resolver: zodResolver(tagSchema),
    defaultValues: defaultValues
      ? { name: defaultValues.name, color: defaultValues.color, description: defaultValues.description }
      : { name: '', color: 'blue', description: '' },
  });

  const selectedColor = watch('color');

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
        }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input label="Name" error={errors.name?.message} {...register('name')} placeholder="e.g., Performance" />

          {/* Color Picker */}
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
              Color
            </label>
            <div className="flex flex-wrap" style={{ gap: 8 }}>
              {Object.entries(TAG_COLORS).map(([name, colors]) => (
                <button
                  key={name}
                  type="button"
                  onClick={() => setValue('color', name as TagFormValues['color'])}
                  className="flex items-center justify-center"
                  title={name}
                  style={{
                    width: 32,
                    height: 32,
                    borderRadius: '50%',
                    background: colors.dot,
                    border: selectedColor === name ? '2px solid var(--c-text)' : '2px solid transparent',
                    cursor: 'pointer',
                    transition: 'all 0.15s',
                  }}
                >
                  {selectedColor === name && <Check style={{ width: 14, height: 14, color: '#fff' }} />}
                </button>
              ))}
            </div>
            {errors.color && (
              <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{errors.color.message}</p>
            )}
          </div>

          <TextArea label="Description" error={errors.description?.message} {...register('description')} placeholder="Brief description of this tag" />
        </div>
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
          {isEditing ? 'Update Tag' : 'Create Tag'}
        </Button>
      </div>
    </form>
  );
}
