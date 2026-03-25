import type { ReactNode } from 'react';

interface PageHeaderProps {
  title: string;
  description?: string;
  actions?: ReactNode;
}

export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <div
      className="flex items-start justify-between"
      style={{ marginBottom: 20 }}
    >
      <div>
        <h1 style={{ fontSize: 22, fontWeight: 700, color: 'var(--c-text)', margin: 0 }}>
          {title}
        </h1>
        {description && (
          <p style={{ fontSize: 13, color: 'var(--c-text-muted)', margin: '4px 0 0' }}>
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex items-center" style={{ gap: 8 }}>
          {actions}
        </div>
      )}
    </div>
  );
}
