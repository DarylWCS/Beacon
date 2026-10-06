import { create } from 'zustand';
import type { EventType, EventTypeCreate, EventTypeUpdate } from '../types/event';
import type { Accumulator, AccumulatorCreate, AccumulatorUpdate } from '../types/accumulator';
import type { Metric, MetricCreate, MetricUpdate } from '../types/metric';
import type { Tag, TagCreate, TagUpdate } from '../types/tag';
import type { CDCMapping, CDCMappingCreate, CDCMappingUpdate } from '../types/cdcMapping';
import { seedEventTypes, seedAccumulators, seedMetrics, seedTags, seedCDCMappings } from './data';

let nextIdCounter = 100;
function generateId(prefix: string) {
  return `${prefix}-${++nextIdCounter}`;
}

function now() {
  return new Date().toISOString();
}

// --- Event Types Store ---

interface EventTypesState {
  items: EventType[];
  getAll: () => EventType[];
  getById: (id: string) => EventType | undefined;
  add: (data: EventTypeCreate) => EventType;
  update: (id: string, data: EventTypeUpdate) => EventType | undefined;
  remove: (id: string) => void;
}

export const useEventTypesStore = create<EventTypesState>((set, get) => ({
  items: [...seedEventTypes],
  getAll: () => get().items,
  getById: (id) => get().items.find((i) => i.id === id),
  add: (data) => {
    const item: EventType = {
      id: generateId('evt'),
      name: data.name,
      description: data.description || '',
      fields: data.fields,
      enable_current_table: data.enable_current_table ?? false,
      current_entity_key: data.current_entity_key ?? [],
      current_version_field: data.current_version_field ?? null,
      created_at: now(),
      updated_at: null,
    };
    set((s) => ({ items: [...s.items, item] }));
    return item;
  },
  update: (id, data) => {
    let updated: EventType | undefined;
    set((s) => ({
      items: s.items.map((i) => {
        if (i.id !== id) return i;
        updated = { ...i, ...data, updated_at: now() };
        return updated;
      }),
    }));
    return updated;
  },
  remove: (id) => set((s) => ({ items: s.items.filter((i) => i.id !== id) })),
}));

// --- Accumulators Store ---

/** The mock seed predates measure views: fill the fields the API now returns. */
type MockInput = Omit<Partial<Accumulator>, 'type' | 'group_by'> & {
  id: string; display_name: string; type: string; group_by?: (string | { field: string; as?: string | null })[];
};

function mockMeasure(a: MockInput): Accumulator {
  return {
    source_kind: 'event', event_sources: [], source_view: null, value_column: null, time_column: 'timestamp',
    detail_level: '1h', is_snapshot: false, filter: '', preaggregate: null, refresh_minutes: null,
    owner: null, definition: null, standard_ref: null, definition_version: 1, changed_at: null,
    build_status: 'draft', build_error: null, built_at: null, built_mode: null,
    view_name: `ct_reporting.kv_${a.id}`, effective_preaggregate: null, effective_refresh_minutes: null,
    created_at: now(), updated_at: null,
    ...a,
    type: a.type as Accumulator['type'],
    group_by: (a.group_by ?? []).map((b) => (typeof b === 'string' ? { field: b } : b)),
  };
}

interface AccumulatorsState {
  items: Accumulator[];
  getAll: () => Accumulator[];
  getById: (id: string) => Accumulator | undefined;
  add: (data: AccumulatorCreate) => Accumulator;
  update: (id: string, data: AccumulatorUpdate) => Accumulator | undefined;
  remove: (id: string) => void;
}

export const useAccumulatorsStore = create<AccumulatorsState>((set, get) => ({
  items: seedAccumulators.map((a) => mockMeasure(a)),
  getAll: () => get().items,
  getById: (id) => get().items.find((i) => i.id === id),
  add: (data) => {
    const item = mockMeasure({ ...data });
    set((s) => ({ items: [...s.items, item] }));
    return item;
  },
  update: (id, data) => {
    let updated: Accumulator | undefined;
    set((s) => ({
      items: s.items.map((i) => {
        if (i.id !== id) return i;
        updated = {
          ...i,
          ...data,
          event_sources: data.event_sources !== undefined ? data.event_sources : i.event_sources,
          updated_at: now(),
        };
        return updated;
      }),
    }));
    return updated;
  },
  remove: (id) => set((s) => ({ items: s.items.filter((i) => i.id !== id) })),
}));

// --- Metrics Store ---

interface MetricsState {
  items: Metric[];
  getAll: () => Metric[];
  getById: (id: string) => Metric | undefined;
  add: (data: MetricCreate) => Metric;
  update: (id: string, data: MetricUpdate) => Metric | undefined;
  remove: (id: string) => void;
}

export const useMetricsStore = create<MetricsState>((set, get) => ({
  items: [...seedMetrics],
  getAll: () => get().items,
  getById: (id) => get().items.find((i) => i.id === id),
  add: (data) => {
    const item: Metric = {
      id: data.id,
      display_name: data.display_name,
      description: data.description || '',
      formula: data.formula,
      unit: data.unit || '',
      thresholds: data.thresholds || null,
      tags: data.tags || [],
      benchmarks: data.benchmarks || [],
      created_at: now(),
      updated_at: null,
    };
    set((s) => ({ items: [...s.items, item] }));
    return item;
  },
  update: (id, data) => {
    let updated: Metric | undefined;
    set((s) => ({
      items: s.items.map((i) => {
        if (i.id !== id) return i;
        updated = { ...i, ...data, updated_at: now() };
        return updated;
      }),
    }));
    return updated;
  },
  remove: (id) => set((s) => ({ items: s.items.filter((i) => i.id !== id) })),
}));

// --- Tags Store ---

interface TagsState {
  items: Tag[];
  getAll: () => Tag[];
  getById: (id: string) => Tag | undefined;
  add: (data: TagCreate) => Tag;
  update: (id: string, data: TagUpdate) => Tag | undefined;
  remove: (id: string) => void;
}

export const useTagsStore = create<TagsState>((set, get) => ({
  items: [...seedTags],
  getAll: () => get().items,
  getById: (id) => get().items.find((i) => i.id === id),
  add: (data) => {
    const item: Tag = {
      id: generateId('tag'),
      name: data.name,
      color: data.color,
      description: data.description || '',
      created_at: now(),
      updated_at: null,
    };
    set((s) => ({ items: [...s.items, item] }));
    return item;
  },
  update: (id, data) => {
    let updated: Tag | undefined;
    set((s) => ({
      items: s.items.map((i) => {
        if (i.id !== id) return i;
        updated = { ...i, ...data, updated_at: now() };
        return updated;
      }),
    }));
    return updated;
  },
  remove: (id) => set((s) => ({ items: s.items.filter((i) => i.id !== id) })),
}));

// --- CDC Mappings Store ---

interface CDCMappingsState {
  items: CDCMapping[];
  getAll: () => CDCMapping[];
  getById: (id: string) => CDCMapping | undefined;
  add: (data: CDCMappingCreate) => CDCMapping;
  update: (id: string, data: CDCMappingUpdate) => CDCMapping | undefined;
  remove: (id: string) => void;
}

export const useCDCMappingsStore = create<CDCMappingsState>((set, get) => ({
  items: [...seedCDCMappings],
  getAll: () => get().items,
  getById: (id) => {
    const item = get().items.find((i) => i.id === id);
    console.log('[CDC STORE getById]', id, 'computed_fields:', JSON.stringify(item?.computed_fields), 'lookups:', JSON.stringify(item?.lookups));
    return item;
  },
  add: (data) => {
    console.log('[CDC STORE add] computed_fields:', JSON.stringify(data.computed_fields), 'lookups:', JSON.stringify(data.lookups));
    const item: CDCMapping = {
      id: generateId('cdc'),
      name: data.name,
      source_table: data.source_table,
      source_schema: data.source_schema,
      operations: data.operations,
      event_type: data.event_type,
      field_mappings: data.field_mappings,
      computed_fields: data.computed_fields || [],
      lookups: data.lookups || [],
      change_columns: data.change_columns || [],
      row_filter: data.row_filter || '',
      trigger_field: data.trigger_field || null,
      trigger_from: data.trigger_from || null,
      trigger_to: data.trigger_to || null,
      active: data.active ?? true,
      description: data.description || '',
      created_at: now(),
      updated_at: null,
    };
    set((s) => ({ items: [...s.items, item] }));
    return item;
  },
  update: (id, data) => {
    console.log('[CDC STORE update]', id, 'computed_fields:', JSON.stringify(data.computed_fields), 'lookups:', JSON.stringify(data.lookups));
    let updated: CDCMapping | undefined;
    set((s) => ({
      items: s.items.map((i) => {
        if (i.id !== id) return i;
        updated = {
          ...i,
          ...data,
          computed_fields: data.computed_fields ?? i.computed_fields ?? [],
          lookups: data.lookups ?? i.lookups ?? [],
          change_columns: data.change_columns ?? i.change_columns ?? [],
          row_filter: data.row_filter ?? i.row_filter ?? '',
          updated_at: now(),
        };
        return updated;
      }),
    }));
    return updated;
  },
  remove: (id) => set((s) => ({ items: s.items.filter((i) => i.id !== id) })),
}));
