import { apiClient } from './client';

/** ct_api app/api/routes/parameters.py */
export interface ParameterKey {
  key: string;
  label: string;
  kind: 'time' | 'minutes' | 'count' | 'percent';
  unit: string;
  description: string;
  per_carrier: boolean;
}

export interface Parameter {
  id: string;
  key: string;
  value: string;
  facility_code: string;
  carrier_code: string;
  effective_from: string;
  notes?: string | null;
  updated_by?: string | null;
  synced_at?: string | null;
}

export interface ParameterInput {
  key: string;
  value: string;
  facility_code: string;
  carrier_code: string;
  effective_from?: string;
  notes?: string | null;
}

export interface ParameterWrite {
  parameter: Parameter | null;
  sync: { status: 'synced' | 'pending'; error?: string | null };
}

export const parametersApi = {
  keys: () => apiClient.get<ParameterKey[]>('/parameters/keys'),
  list: () => apiClient.get<Parameter[]>('/parameters'),
  create: (data: ParameterInput) => apiClient.post<ParameterWrite>('/parameters', data),
  update: (id: string, data: ParameterInput) => apiClient.put<ParameterWrite>(`/parameters/${id}`, data),
  remove: (id: string) => apiClient.delete(`/parameters/${id}`),
  resync: () => apiClient.post<{ pushed: number; failed: number; error: string | null }>('/parameters/resync'),
};
