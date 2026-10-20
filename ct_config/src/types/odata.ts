/** ct-odata settings (docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md). */

export type OdataKind = 'dimension' | 'fact' | 'detail';

/** One rv_ / dv_ view ct-odata may expose. A view with no enabled row is not served. */
export interface OdataView {
  view: string;
  kind: OdataKind;
  /** The column a fact/detail read must be filtered on (the window rule). A detail view
   *  without one is read whole. */
  date_column: string | null;
  /** The OData entity key; null on an rv_ view = its replica table's sorting key. */
  key_columns: string[] | null;
  enabled: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export type OdataViewIn = Omit<OdataView, 'view' | 'created_at' | 'updated_at'>;

/** A ct_reporting view and its date-typed columns, configured or not. */
export interface OdataCandidate {
  view: string;
  date_columns: string[];
  configured: boolean;
  /** rv_ only: rows in the replica table, i.e. what a whole read downloads. */
  rows?: number | null;
}

export interface OdataInfo {
  public_url: string;
}
