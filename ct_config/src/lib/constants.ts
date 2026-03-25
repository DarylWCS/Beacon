export const ACCUMULATOR_TYPES = ['COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'LAST', 'RATE', 'DISTINCT'] as const;

export const SOURCE_FIELD_REQUIRED_TYPES: readonly string[] = ['SUM', 'AVG', 'MIN', 'MAX', 'LAST'];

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
