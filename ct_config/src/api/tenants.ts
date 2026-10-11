import { apiClient } from './client';

export interface TenantScope {
  user: string;
  tenant_id: number;
  tenant_name: string;
  timezone: string;
}

export interface TenantCompany {
  tenant_id: number;
  company_code: string;
  name: string;
  enabled: boolean;
}

export const tenantsApi = {
  /** The current user's tenant: what every read is limited to. */
  scope: () => apiClient.get<TenantScope>('/tenants/scope'),
  companies: (tenantId: number) => apiClient.get<TenantCompany[]>(`/tenants/${tenantId}/companies`),
};
