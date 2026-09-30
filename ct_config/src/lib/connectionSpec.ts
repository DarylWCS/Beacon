import type { ConnType } from '../types/connection';

export interface FieldDef {
  name: string;
  label: string;
  secret?: boolean;
  type?: 'text' | 'number' | 'checkbox';
}

// Mirrors ct_api/app/connections_spec.py — keep in sync.
export const CONNECTION_SPEC: Record<ConnType, FieldDef[]> = {
  db2: [
    { name: 'host', label: 'Host' },
    { name: 'port', label: 'Port', type: 'number' },
    { name: 'database', label: 'Database' },
    { name: 'user', label: 'User' },
    { name: 'password', label: 'Password', secret: true },
  ],
  postgres: [
    { name: 'instance', label: 'Cloud SQL Instance' },
    { name: 'db', label: 'Database' },
    { name: 'user', label: 'User' },
    { name: 'password', label: 'Password', secret: true },
  ],
  clickhouse: [
    { name: 'host', label: 'Host' },
    { name: 'port', label: 'Port', type: 'number' },
    { name: 'user', label: 'User' },
    { name: 'database', label: 'Database' },
    { name: 'secure', label: 'Secure (TLS)', type: 'checkbox' },
    { name: 'password', label: 'Password', secret: true },
  ],
  csv: [{ name: 'root', label: 'Drop folder (mounted path)' }],
  snowflake: [
    { name: 'account', label: 'Account' },
    { name: 'user', label: 'User' },
    { name: 'warehouse', label: 'Warehouse' },
    { name: 'role', label: 'Role' },
    { name: 'database', label: 'Database' },
    { name: 'private_key_path', label: 'Private Key Path (mounted file)' },
    { name: 'passphrase', label: 'Key Passphrase', secret: true },
  ],
};
