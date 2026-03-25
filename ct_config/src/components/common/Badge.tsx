import type { ReactNode } from 'react';

type BadgeVariant = 'default' | 'success' | 'danger' | 'warning' | 'info' | 'purple';

interface BadgeProps {
  variant?: BadgeVariant;
  children: ReactNode;
  className?: string;
}

const variantStyles: Record<BadgeVariant, { bg: string; text: string; dot: string }> = {
  default: { bg: 'var(--c-bg-subtle)', text: 'var(--c-text-secondary)', dot: 'var(--c-text-label)' },
  success: { bg: '#ecfdf5', text: '#059669', dot: '#10b981' },
  danger: { bg: '#fef2f2', text: '#dc2626', dot: '#ef4444' },
  warning: { bg: '#fefce8', text: '#ca8a04', dot: '#eab308' },
  info: { bg: '#eef2ff', text: '#4f46e5', dot: '#6366f1' },
  purple: { bg: '#f5f3ff', text: '#7c3aed', dot: '#8b5cf6' },
};

export function Badge({ variant = 'default', children, className }: BadgeProps) {
  const styles = variantStyles[variant];

  return (
    <span
      className={className}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 5,
        borderRadius: 9999,
        padding: '3px 10px',
        fontSize: 12,
        fontWeight: 500,
        background: styles.bg,
        color: styles.text,
      }}
    >
      <span
        style={{
          width: 6,
          height: 6,
          borderRadius: '50%',
          background: styles.dot,
          flexShrink: 0,
        }}
      />
      {children}
    </span>
  );
}
