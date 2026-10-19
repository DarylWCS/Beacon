/** Scope strings <-> form state for the API client pages.
 *  ct-query reads dataset:* / dataset:<name> / sql; ct-odata reads the odata: ones
 *  (odata:measures, odata:dimensions, odata:detail:* , odata:detail:<view>). */

export interface DatasetScopeState {
  all: boolean;
  selected: Set<string>;
  sql: boolean;
}

export type DetailMode = 'none' | 'all' | 'some';

export interface OdataScopeState {
  measures: boolean;
  dimensions: boolean;
  detail: DetailMode;
  detailViews: Set<string>;
  pageSize: number;
  windowDays: number;
}

export function datasetStateFrom(scopes: string[]): DatasetScopeState {
  return {
    all: scopes.includes('dataset:*'),
    selected: new Set(scopes.filter((s) => s.startsWith('dataset:') && s !== 'dataset:*')
      .map((s) => s.slice('dataset:'.length))),
    sql: scopes.includes('sql'),
  };
}

export function odataStateFrom(scopes: string[], pageSize = 10000, windowDays = 92): OdataScopeState {
  const views = scopes.filter((s) => s.startsWith('odata:detail:') && s !== 'odata:detail:*')
    .map((s) => s.slice('odata:detail:'.length));
  return {
    measures: scopes.includes('odata:measures'),
    dimensions: scopes.includes('odata:dimensions'),
    detail: scopes.includes('odata:detail:*') ? 'all' : views.length ? 'some' : 'none',
    detailViews: new Set(views),
    pageSize,
    windowDays,
  };
}

export function toScopes(ds: DatasetScopeState, od: OdataScopeState): string[] {
  const out: string[] = [];
  if (ds.all) out.push('dataset:*');
  else for (const name of ds.selected) out.push(`dataset:${name}`);
  if (ds.sql) out.push('sql');
  if (od.measures) out.push('odata:measures');
  // a measure is not usable without its dimensions: ct-api adds them too
  if (od.dimensions || od.measures) out.push('odata:dimensions');
  if (od.detail === 'all') out.push('odata:detail:*');
  else if (od.detail === 'some') for (const v of od.detailViews) out.push(`odata:detail:${v}`);
  return out;
}

export function hasOdata(scopes: string[]): boolean {
  return scopes.some((s) => s.startsWith('odata:'));
}

/** The scopes as a person reads them in the list. */
export function formatScopes(scopes: string[]): string {
  if (scopes.length === 0) return '—';
  const detail = scopes.filter((s) => s.startsWith('odata:detail:') && s !== 'odata:detail:*').length;
  const out: string[] = [];
  for (const s of scopes) {
    if (s === 'dataset:*') out.push('all datasets');
    else if (s.startsWith('dataset:')) out.push(s.slice('dataset:'.length));
    else if (s === 'sql') out.push('sql');
    else if (s === 'odata:measures') out.push('OData measures');
    else if (s === 'odata:dimensions' && !scopes.includes('odata:measures')) out.push('OData dimensions');
    else if (s === 'odata:detail:*') out.push('OData detail (all)');
  }
  if (detail) out.push(`OData detail (${detail} view${detail === 1 ? '' : 's'})`);
  return out.join(', ');
}

/** The Power Query (M) for a measure table, as the spec's "Power BI set-up" gives it. */
export function powerBiTemplate(url: string): string {
  return [
    '// Control Tower OData: sign in with Basic -- user name = the API client name, password = its key.',
    '// Change kv_your_measure to the measure table you want; the bucket line keeps it as local time.',
    'let',
    `    Source = OData.Feed("${url}", null, [Implementation = "2.0"]),`,
    '    kv     = Source{[Name = "kv_your_measure", Signature = "table"]}[Data],',
    '    local  = Table.TransformColumns(kv, {{"bucket", DateTimeZone.RemoveZone, type datetime}})',
    'in',
    '    local',
  ].join('\n');
}
