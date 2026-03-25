import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { clsx } from 'clsx';
import { Loader2 } from 'lucide-react';

type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost';
type ButtonSize = 'sm' | 'md' | 'lg';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
}

const variantStyles: Record<ButtonVariant, React.CSSProperties> = {
  primary: {
    background: 'var(--c-accent)',
    color: '#fff',
    border: 'none',
    boxShadow: '0 1px 2px rgba(99,102,241,0.25)',
  },
  secondary: {
    background: 'var(--c-bg-card)',
    color: 'var(--c-text-secondary)',
    border: '1px solid var(--c-border)',
    boxShadow: 'none',
  },
  danger: {
    background: '#ef4444',
    color: '#fff',
    border: 'none',
    boxShadow: 'none',
  },
  ghost: {
    background: 'transparent',
    color: 'var(--c-text-secondary)',
    border: 'none',
    boxShadow: 'none',
  },
};

const sizeStyles: Record<ButtonSize, React.CSSProperties> = {
  sm: { padding: '5px 10px', fontSize: 12 },
  md: { padding: '7px 14px', fontSize: 13 },
  lg: { padding: '9px 18px', fontSize: 14 },
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      variant = 'primary',
      size = 'md',
      loading = false,
      disabled,
      className,
      children,
      style,
      ...props
    },
    ref,
  ) => {
    const isDisabled = disabled || loading;

    return (
      <button
        ref={ref}
        disabled={isDisabled}
        className={clsx(
          'inline-flex items-center justify-center font-medium',
          className,
        )}
        style={{
          borderRadius: 8,
          gap: 5,
          fontWeight: 500,
          fontFamily: 'inherit',
          cursor: isDisabled ? 'default' : 'pointer',
          transition: 'all 0.15s',
          opacity: isDisabled ? 0.6 : 1,
          outline: 'none',
          ...variantStyles[variant],
          ...sizeStyles[size],
          ...style,
        }}
        {...props}
      >
        {loading && <Loader2 className="animate-spin" style={{ width: 14, height: 14 }} />}
        {children}
      </button>
    );
  },
);

Button.displayName = 'Button';
