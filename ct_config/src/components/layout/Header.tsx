import { Bell, Sun, Moon, Palette } from 'lucide-react';
import { useThemeStore } from '../../store/theme';

const themeLabels = {
  light: 'Light',
  dark: 'Dark',
  smart: 'Smart',
} as const;

export function Header() {
  const { theme, cycleTheme } = useThemeStore();

  const ThemeIcon = theme === 'dark' ? Sun : theme === 'smart' ? Palette : Moon;

  return (
    <header
      className="flex items-center"
      style={{
        height: 56,
        background: 'var(--c-bg-header)',
        borderBottom: '1px solid var(--c-border)',
        padding: '0 24px',
        gap: 12,
      }}
    >
      {/* Spacer */}
      <div className="flex-1" />

      {/* Theme Toggle */}
      <button
        onClick={cycleTheme}
        title={`Theme: ${themeLabels[theme]} (click to change)`}
        className="flex items-center"
        style={{
          padding: '5px 10px',
          borderRadius: 8,
          border: '1px solid var(--c-border)',
          background: 'var(--c-bg-card)',
          cursor: 'pointer',
          color: 'var(--c-text-secondary)',
          transition: 'all 0.15s',
          gap: 6,
          fontSize: 12,
          fontWeight: 500,
          fontFamily: 'inherit',
        }}
        onMouseEnter={(e) => { e.currentTarget.style.background = 'var(--c-bg-hover)'; }}
        onMouseLeave={(e) => { e.currentTarget.style.background = 'var(--c-bg-card)'; }}
      >
        <ThemeIcon style={{ width: 14, height: 14 }} />
        {themeLabels[theme]}
      </button>

      {/* Notification Bell */}
      <button
        className="relative"
        title="Notifications"
        style={{
          padding: 8,
          borderRadius: 8,
          border: 'none',
          background: 'transparent',
          cursor: 'pointer',
          color: 'var(--c-text-label)',
          transition: 'all 0.15s',
        }}
        onMouseEnter={(e) => { e.currentTarget.style.background = 'var(--c-bg-hover)'; }}
        onMouseLeave={(e) => { e.currentTarget.style.background = 'transparent'; }}
      >
        <Bell style={{ width: 18, height: 18 }} />
      </button>

      {/* User Avatar */}
      <div
        className="flex items-center justify-center shrink-0"
        title="User"
        style={{
          width: 32,
          height: 32,
          borderRadius: '50%',
          background: 'var(--c-avatar-gradient)',
          cursor: 'pointer',
        }}
      >
        <span style={{ fontSize: 12, fontWeight: 600, color: '#fff' }}>
          U
        </span>
      </div>
    </header>
  );
}
