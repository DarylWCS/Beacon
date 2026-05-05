import { forwardRef, type TextareaHTMLAttributes } from 'react';

interface TextAreaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
  error?: string;
}

export const TextArea = forwardRef<HTMLTextAreaElement, TextAreaProps>(
  ({ label, error, className, id, style: extraStyle, ...props }, ref) => {
    const textareaId = id || props.name;

    return (
      <div style={{ width: '100%' }}>
        {label && (
          <label
            htmlFor={textareaId}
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
        <textarea
          ref={ref}
          id={textareaId}
          className={className}
          style={{
            display: 'block',
            width: '100%',
            padding: '8px 12px',
            borderRadius: 8,
            border: error ? '1.5px solid #ef4444' : '1.5px solid var(--c-border)',
            fontSize: 13,
            fontFamily: 'inherit',
            color: 'var(--c-text)',
            outline: 'none',
            transition: 'border-color 0.15s',
            background: 'var(--c-bg-input)',
            resize: 'vertical',
            ...extraStyle,
          }}
          onFocus={(e) => {
            e.currentTarget.style.borderColor = error ? '#ef4444' : '#6366f1';
          }}
          onBlur={(e) => {
            e.currentTarget.style.borderColor = error ? '#ef4444' : 'var(--c-border)';
          }}
          rows={3}
          {...props}
        />
        {error && (
          <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{error}</p>
        )}
      </div>
    );
  },
);

TextArea.displayName = 'TextArea';
