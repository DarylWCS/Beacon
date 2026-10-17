import { apiClient } from '../lib/api'
import type { ParamValue, Report, ReportRun, ReportSort } from '../types/report'

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

export interface RunBody {
  params: Record<string, ParamValue>; sort?: ReportSort | null; offset?: number; limit?: number
  /** The board's Date: date presets count from it. */
  as_of?: string | null
  /** An exception table: the RAG column (red first) and breached-only. */
  rag_column?: string | null
  only?: 'breached' | 'all' | null
}

export function listReports(): Promise<Report[]> {
  return apiClient.get<Report[]>('/reports')
}

export function runReport(id: string, body: RunBody): Promise<ReportRun> {
  return apiClient.post<ReportRun>(`/reports/${encodeURIComponent(id)}/run`, body)
}

export function reportOptions(id: string, param: string, params: Record<string, ParamValue>,
  asOf: string | null = null): Promise<string[]> {
  return apiClient
    .post<{ values: string[] }>(`/reports/${encodeURIComponent(id)}/options/${encodeURIComponent(param)}`, { params, ...(asOf ? { as_of: asOf } : {}) })
    .then((r) => r.values)
}

/** The CSV for the current criteria, and the row cap if the export stopped at it. */
export async function exportReport(id: string, body: RunBody): Promise<{ blob: Blob; truncatedAt: number | null }> {
  const res = await fetch(`${BASE_URL}/reports/${encodeURIComponent(id)}/export`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  if (!res.ok) {
    let message = `Export failed with status ${res.status}`
    try { const err = await res.json(); if (err.detail) message = String(err.detail) } catch { /* default */ }
    throw new Error(message)
  }
  const cap = res.headers.get('X-Report-Truncated')
  return { blob: await res.blob(), truncatedAt: cap ? Number(cap) : null }
}
