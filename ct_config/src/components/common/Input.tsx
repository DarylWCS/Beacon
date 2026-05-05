import { forwardRef, useState, type InputHTMLAttributes } from 'react';
import { Eye, EyeOff } from 'lucide-react';

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ label, error, className, id, type, style: extraStyle, ...props }, ref) => {
    const inputId = id || props.name;
    const isPassword = type === 'password';
    const [showPassword, setShowPassword] = useState(false);

    return (
      <div style={{ width: '100%' }}>
        {label && (
          <label
            htmlFor={inputId}
            style={{
              display: 'block',
              fontSize: 11,
              fontWeight: 500,
              color: 'var(--c-text-muted)',
              textTransform: 'uppercase',
              letterSpacing: '0.04em',
              marginBottom: 4,
            }}
          >
            {label}
          </label>
        )}
        <div style={{ position: 'relative' }}>
          <input
            ref={ref}
            id={inputId}
            className={className}
            type={isPassword && showPassword ? 'text' : type}
            style={{
              display: 'block',
              width: '100%',
              padding: isPassword ? '8px 36px 8px 12px' : '8px 12px',
              borderRadius: 8,
              border: error ? '1.5px solid #ef4444' : '1.5px solid var(--c-border)',
              fontSize: 13,
              fontFamily: 'inherit',
              color: 'var(--c-text)',
              outline: 'none',
              transition: 'border-color 0.15s',
              background: 'var(--c-bg-input)',
              ...extraStyle,
            }}
            onFocus={(e) => {
              e.currentTarget.style.borderColor = error ? '#ef4444' : 'var(--c-accent)';
            }}
            onBlur={(e) => {
              e.currentTarget.style.borderColor = error ? '#ef4444' : 'var(--c-border)';
            }}
            {...props}
          />
          {isPassword && (
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              tabIndex={-1}
              style={{
                position: 'absolute',
                right: 8,
                top: '50%',
                transform: 'translateY(-50%)',
                padding: 4,
                border: 'none',
                background: 'transparent',
                cursor: 'pointer',
                color: 'var(--c-text-label)',
                display: 'flex',
                alignItems: 'center',
              }}
            >
              {showPassword
                ? <EyeOff style={{ width: 16, height: 16 }} />
                : <Eye style={{ width: 16, height: 16 }} />
              }
            </button>
          )}
        </div>
        {error && (
          <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{error}</p>
        )}
      </div>
    );
  },
);

Input.displayName = 'Input';
