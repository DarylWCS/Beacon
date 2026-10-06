import { useMemo } from 'react';
import { useForm, useFieldArray } from 'react-hook-form';
import { useQuery } from '@tanstack/react-query';
import { metricsApi } from '../../api/metrics';
import { zodResolver } from '@hookform/resolvers/zod';
import { metricSchema, type MetricFormValues } from '../../lib/schemas/metric';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Button } from '../common/Button';
import { Plus, X } from 'lucide-react';
import { DETAIL_LEVEL_LABELS, TAG_COLORS } from '../../lib/constants';
import { useAccumulators } from '../../hooks/useAccumulators';
import { useTags } from '../../hooks/useTags';
import type { Metric } from '../../types/metric';

interface MetricFormProps {
  defaultValues?: Metric;
  isEditing?: boolean;
  onSubmit: (data: MetricFormValues) => void;
  loading?: boolean;
}

export function MetricForm({ defaultValues, isEditing, onSubmit, loading }: MetricFormProps) {
  const { data: accData } = useAccumulators();
  const { data: tagData } = useTags();
  const accumulators = useMemo(() => accData?.data ?? [], [accData]);
  const tags = tagData?.data ?? [];

  const { register, control, handleSubmit, watch, setValue, formState: { errors } } = useForm<MetricFormValues>({
    resolver: zodResolver(metricSchema),
    defaultValues: defaultValues
      ? {
          id: defaultValues.id,
          display_name: defaultValues.display_name,
          description: defaultValues.description,
          formula: defaultValues.formula,
          unit: defaultValues.unit,
          thresholds_red: defaultValues.thresholds?.red || '',
          thresholds_amber: defaultValues.thresholds?.amber || '',
          thresholds_green: defaultValues.thresholds?.green || '',
          tags: defaultValues.tags,
          benchmarks: defaultValues.benchmarks,
          compare_last_year: defaultValues.compare_last_year ?? false,
          owner: defaultValues.owner ?? '',
          standard_ref: defaultValues.standard_ref ?? '',
        }
      : {
          id: '', display_name: '', description: '', formula: '', unit: '',
          thresholds_red: '', thresholds_amber: '', thresholds_green: '',
          tags: [], benchmarks: [], compare_last_year: false, owner: '', standard_ref: '',
        },
  });

  const { fields: benchmarkFields, append: addBenchmark, remove: removeBenchmark } = useFieldArray({
    control,
    name: 'benchmarks',
  });

  const selectedTags = watch('tags') || [];
  const formula = watch('formula') || '';

  // What a card can do with this metric, worked out from the measures as the formula is
  // typed: the breakdowns every measure shares, and the coarsest detail level.
  const shape = useMemo(() => {
    const ids = new Set(formula.match(/[A-Za-z_][A-Za-z0-9_]*/g) ?? []);
    const used = accumulators.filter((a) => ids.has(a.id));
    if (used.length === 0) return null;
    let shared: string[] | null = null;
    for (const a of used) {
      const names = a.group_by.map((b) => b.as || b.field);
      shared = shared === null ? names : shared.filter((n) => names.includes(n));
    }
    const order = ['1m', '15m', '1h', '1d'];
    const level = used.map((a) => a.detail_level).sort((x, y) => order.indexOf(y) - order.indexOf(x))[0];
    return { breakdowns: (shared ?? []).sort(), level, measures: used };
  }, [formula, accumulators]);

  const daxQuery = useQuery({
    queryKey: ['metrics', defaultValues?.id, 'dax', defaultValues?.definition_version],
    queryFn: () => metricsApi.dax(defaultValues!.id),
    enabled: !!defaultValues?.id,
    retry: false,
  });

  function toggleTag(tagId: string) {
    const current = selectedTags;
    if (current.includes(tagId)) {
      setValue('tags', current.filter((t) => t !== tagId));
    } else {
      setValue('tags', [...current, tagId]);
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      {/* Metric Details */}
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
          Metric Details
        </h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input
            label="ID"
            error={errors.id?.message}
            {...register('id')}
            placeholder="e.g., late_pct"
            disabled={isEditing}
            style={isEditing ? { opacity: 0.6 } : undefined}
          />
          <Input label="Display Name" error={errors.display_name?.message} {...register('display_name')} placeholder="e.g., Late Delivery %" />
          <TextArea label="Description" error={errors.description?.message} {...register('description')} placeholder="What does this metric measure?" />
          <div>
            <TextArea
              label="Formula"
              error={errors.formula?.message}
              {...register('formula')}
              placeholder="e.g., IF(total_deliveries > 0, (late_count / total_deliveries) * 100, 0)"
              rows={3}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
            {accumulators.length > 0 && (
              <p style={{ marginTop: 6, fontSize: 11, color: 'var(--c-text-label)' }}>
                Available references: {accumulators.map((a) => a.id).join(', ')}
              </p>
            )}
          </div>
          <Input label="Unit" error={errors.unit?.message} {...register('unit')} placeholder="e.g., %, $, score" />
          {shape && (
            <div style={{ fontSize: 12, color: 'var(--c-text-muted)', display: 'flex', flexDirection: 'column', gap: 4 }}>
              <span>
                <strong style={{ color: 'var(--c-text-secondary)' }}>Breakdowns: </strong>
                {shape.breakdowns.length ? shape.breakdowns.join(', ') : 'none shared by all its measures'}
              </span>
              <span>
                <strong style={{ color: 'var(--c-text-secondary)' }}>Finest card bucket: </strong>
                {DETAIL_LEVEL_LABELS[shape.level] ?? shape.level}
              </span>
              {shape.measures.some((a) => a.build_status !== 'live') && (
                <span style={{ color: '#ca8a04' }}>
                  Not live yet: {shape.measures.filter((a) => a.build_status !== 'live').map((a) => a.id).join(', ')}.
                  Cards on this metric will fail until they build.
                </span>
              )}
            </div>
          )}
          <label className="flex items-start" style={{ gap: 10, cursor: 'pointer' }}>
            <input type="checkbox" {...register('compare_last_year')} style={{ marginTop: 3 }} />
            <span>
              <span style={{ fontSize: 13, color: 'var(--c-text)' }}>Show last year</span>
              <span style={{ display: 'block', fontSize: 12, color: 'var(--c-text-muted)' }}>
                Cards add the same period a year earlier; the Power BI export adds LY and YoY % measures.
              </span>
            </span>
          </label>
          <div className="flex" style={{ gap: 12, flexWrap: 'wrap' }}>
            <div style={{ flex: 2, minWidth: 200 }}><Input label="Owner" {...register('owner')} placeholder="Who answers questions about it" /></div>
            <div style={{ flex: 1, minWidth: 140 }}><Input label="Standard reference" error={errors.standard_ref?.message} {...register('standard_ref')} placeholder="e.g. M-073" /></div>
          </div>
          {defaultValues && (
            <p style={{ fontSize: 12, color: 'var(--c-text-label)', margin: 0 }}>
              Version {defaultValues.definition_version ?? 1}
              {defaultValues.changed_at ? `, formula last changed ${new Date(defaultValues.changed_at).toLocaleDateString()}` : ''}.
            </p>
          )}
        </div>
      </div>

      {/* Thresholds */}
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
          Thresholds
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          An operator and a number per colour, e.g. red &lt; 95, amber &lt; 98, green &gt;= 98. The first that holds wins.
          Beacon and Power BI use the same rules. Leave empty if not needed.
        </p>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
          <div>
            <div className="flex items-center" style={{ gap: 6, marginBottom: 4 }}>
              <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#ef4444' }} />
              <label style={{ fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Red</label>
            </div>
            <Input placeholder="< 95" error={errors.thresholds_red?.message} {...register('thresholds_red')} />
          </div>
          <div>
            <div className="flex items-center" style={{ gap: 6, marginBottom: 4 }}>
              <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#eab308' }} />
              <label style={{ fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Amber</label>
            </div>
            <Input placeholder="< 98" error={errors.thresholds_amber?.message} {...register('thresholds_amber')} />
          </div>
          <div>
            <div className="flex items-center" style={{ gap: 6, marginBottom: 4 }}>
              <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#10b981' }} />
              <label style={{ fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Green</label>
            </div>
            <Input placeholder=">= 98" error={errors.thresholds_green?.message} {...register('thresholds_green')} />
          </div>
        </div>
      </div>

      {/* Tags */}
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
          Tags
        </h3>
        {tags.length === 0 ? (
          <p style={{ fontSize: 13, color: 'var(--c-text-muted)' }}>No tags available. Create tags first.</p>
        ) : (
          <div className="flex flex-wrap" style={{ gap: 8 }}>
            {tags.map((tag) => {
              const isSelected = selectedTags.includes(tag.id);
              const colors = TAG_COLORS[tag.color];
              return (
                <button
                  key={tag.id}
                  type="button"
                  onClick={() => toggleTag(tag.id)}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 5,
                    borderRadius: 9999,
                    padding: '5px 12px',
                    fontSize: 12,
                    fontWeight: 500,
                    fontFamily: 'inherit',
                    cursor: 'pointer',
                    transition: 'all 0.15s',
                    border: isSelected ? `2px solid ${colors?.dot || 'var(--c-accent)'}` : '2px solid var(--c-border)',
                    background: isSelected ? (colors?.bg || 'var(--c-accent-light)') : 'transparent',
                    color: isSelected ? (colors?.text || 'var(--c-accent)') : 'var(--c-text-secondary)',
                  }}
                >
                  <span style={{ width: 6, height: 6, borderRadius: '50%', background: colors?.dot || '#999' }} />
                  {tag.name}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Benchmarks */}
      <div
        style={{
          background: 'var(--c-bg-card)',
          borderRadius: 12,
          border: '1px solid var(--c-border)',
          padding: 24,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 16 }}>
          Benchmarks
        </h3>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
          Target or reference values for this metric.
        </p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {benchmarkFields.map((field, index) => (
            <div key={field.id} className="flex items-start" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Input placeholder="Name (e.g., SLA Target)" error={errors.benchmarks?.[index]?.name?.message} {...register(`benchmarks.${index}.name`)} />
              </div>
              <div style={{ width: 120 }}>
                <Input placeholder="Value" type="number" step="any" error={errors.benchmarks?.[index]?.value?.message} {...register(`benchmarks.${index}.value`)} />
              </div>
              <div style={{ flex: 1 }}>
                <Input placeholder="Description" {...register(`benchmarks.${index}.description`)} />
              </div>
              <button
                type="button"
                onClick={() => removeBenchmark(index)}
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
          ))}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => addBenchmark({ name: '', value: 0, description: '' })}
          style={{ marginTop: 12 }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          Add Benchmark
        </Button>
      </div>

      {defaultValues && (
        <div style={{ background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)', padding: 24, marginTop: 16 }}>
          <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>Power BI (DAX)</h3>
          <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 12 }}>
            Generated from the saved definition. Paste into a Power BI model, or download every metric at once from
            /api/v1/metrics/export/powerbi.dax.
          </p>
          <pre style={{ padding: 12, background: 'var(--c-bg-subtle)', borderRadius: 8, fontSize: 11, overflowX: 'auto', whiteSpace: 'pre', margin: 0 }}>
            {daxQuery.isLoading ? 'Loading…' : daxQuery.isError ? (daxQuery.error as Error).message : daxQuery.data}
          </pre>
        </div>
      )}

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
          {isEditing ? 'Update Metric' : 'Create Metric'}
        </Button>
      </div>
    </form>
  );
}
