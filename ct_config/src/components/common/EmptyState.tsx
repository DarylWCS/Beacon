import type { ReactNode } from 'react';
import { Inbox } from 'lucide-react';

interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}

export function EmptyState({ icon, title, description, action }: EmptyStateProps) {
  return (
    <div
      className="flex flex-col items-center justify-center text-center"
      style={{
        borderRadius: 12,
        border: '2px dashed var(--c-border)',
        background: 'var(--c-bg-card)',
        padding: '64px 24px',
      }}
    >
      <div style={{ marginBottom: 16, color: 'var(--c-text-label)' }}>
        {icon || <Inbox style={{ width: 48, height: 48 }} />}
      </div>
      <h3 style={{ fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 }}>
        {title}
      </h3>
      <p style={{ fontSize: 13, color: 'var(--c-text-muted)', marginBottom: 24, maxWidth: 320 }}>
        {description}
      </p>
      {action && <div>{action}</div>}
    </div>
  );
}
