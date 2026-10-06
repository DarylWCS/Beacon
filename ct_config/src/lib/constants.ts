export const ACCUMULATOR_TYPES = ['COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'LAST', 'DISTINCT'] as const;

/** How the measure form names each aggregate. */
export const AGGREGATE_LABELS: Record<(typeof ACCUMULATOR_TYPES)[number], string> = {
  COUNT: 'Count', SUM: 'Sum', AVG: 'Average', MIN: 'Minimum', MAX: 'Maximum',
  LAST: 'Last value', DISTINCT: 'Distinct count',
};

export const DETAIL_LEVEL_LABELS: Record<string, string> = {
  '1m': '1 minute', '15m': '15 minutes', '1h': 'Hour', '1d': 'Day',
};

export const EVENT_FIELD_TYPES = ['string', 'number', 'boolean', 'date'] as const;

export const TAG_COLORS: Record<string, { bg: string; text: string; dot: string }> = {
  blue:   { bg: '#eef2ff', text: '#4f46e5', dot: '#6366f1' },
  green:  { bg: '#ecfdf5', text: '#059669', dot: '#10b981' },
  red:    { bg: '#fef2f2', text: '#dc2626', dot: '#ef4444' },
  yellow: { bg: '#fefce8', text: '#ca8a04', dot: '#eab308' },
  purple: { bg: '#f5f3ff', text: '#7c3aed', dot: '#8b5cf6' },
  orange: { bg: '#fff7ed', text: '#c2410c', dot: '#f97316' },
  teal:   { bg: '#f0fdfa', text: '#0d9488', dot: '#14b8a6' },
  pink:   { bg: '#fdf2f8', text: '#be185d', dot: '#ec4899' },
};

export const METRIC_UNITS = ['%', '$', 'count', 'score', 'hrs', 'days', 'rate'] as const;
