import { useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  LayoutDashboard,
  Zap,
  Calculator,
  BarChart3,
  Target,
  SlidersHorizontal,
  Table2,
  Tag,
  Cable,
  Database,
  Share2,
  Plug,
  KeyRound,
  GitBranch,
  Layers,
  ChevronLeft,
} from 'lucide-react';
import { clsx } from 'clsx';

const navigation = [
  { name: 'Dashboard', to: '/', icon: LayoutDashboard },
  { name: 'Events', to: '/events', icon: Zap },
  { name: 'Measures', to: '/accumulators', icon: Calculator },
  { name: 'Metrics', to: '/metrics', icon: BarChart3 },
  { name: 'Budgets', to: '/budgets', icon: Target },
  { name: 'Parameters', to: '/parameters', icon: SlidersHorizontal },
  { name: 'Reports', to: '/reports', icon: Table2 },
  { name: 'Tags', to: '/tags', icon: Tag },
  { name: 'CDC Mappings', to: '/cdc-mappings', icon: Cable },
  { name: 'Replication', to: '/batch-feeds', icon: Database },
  { name: 'OData Views', to: '/odata-views', icon: Share2 },
  { name: 'Schema', to: '/schema', icon: Layers },
  { name: 'Connections', to: '/connections', icon: Plug },
  { name: 'API Clients', to: '/api-clients', icon: KeyRound },
  { name: 'Pipeline', to: '/pipeline', icon: GitBranch },
];

export function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);

  return (
    <aside
      className="flex h-full flex-col shrink-0 border-r"
      style={{
        width: collapsed ? 64 : 240,
        transition: 'width 0.25s cubic-bezier(.4,0,.2,1)',
        background: 'var(--c-bg-sidebar)',
        borderColor: 'var(--c-border)',
      }}
    >
      {/* Logo + App Name */}
      <div
        className="flex items-center gap-2.5 overflow-hidden"
        style={{
          height: 56,
          padding: '0 12px',
          borderBottom: '1px solid var(--c-border-light)',
        }}
      >
        <img
          src="/ct_config.png"
          alt="CTconfig"
          className="shrink-0"
          style={{ width: 38, height: 34, borderRadius: 8, objectFit: 'contain' }}
        />
        {!collapsed && (
          <span className="whitespace-nowrap" style={{ color: 'var(--c-text)' }}>
            <span style={{ fontSize: 15, fontWeight: 700 }}>CT</span>
            <span style={{ fontSize: 15, fontWeight: 400 }}>config</span>
          </span>
        )}
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-hidden" style={{ padding: '8px 8px' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {navigation.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                clsx(
                  'flex items-center overflow-hidden',
                  isActive
                    ? 'nav-item-active'
                    : 'nav-item-inactive',
                )
              }
              style={({ isActive }) => ({
                padding: '8px 12px',
                borderRadius: 8,
                gap: 10,
                fontSize: 13.5,
                fontWeight: isActive ? 600 : 400,
                color: isActive ? 'var(--c-text-active)' : 'var(--c-text-secondary)',
                background: isActive ? 'var(--c-bg-active)' : 'transparent',
                transition: 'all 0.15s',
                textDecoration: 'none',
              })}
              onMouseEnter={(e) => {
                const el = e.currentTarget;
                if (!el.classList.contains('nav-item-active')) {
                  el.style.background = 'var(--c-bg-hover)';
                }
              }}
              onMouseLeave={(e) => {
                const el = e.currentTarget;
                if (!el.classList.contains('nav-item-active')) {
                  el.style.background = 'transparent';
                }
              }}
            >
              <item.icon className="shrink-0" style={{ width: 18, height: 18 }} />
              {!collapsed && <span>{item.name}</span>}
            </NavLink>
          ))}
        </div>
      </nav>

      {/* Collapse Button */}
      <div style={{ padding: 8 }}>
        <button
          onClick={() => setCollapsed(!collapsed)}
          className="flex w-full items-center justify-center"
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          style={{
            padding: 8,
            borderRadius: 8,
            background: 'var(--c-bg-hover)',
            border: 'none',
            cursor: 'pointer',
            transition: 'all 0.15s',
          }}
        >
          <ChevronLeft
            style={{
              width: 16,
              height: 16,
              color: 'var(--c-text-label)',
              transition: 'transform 0.25s',
              transform: collapsed ? 'rotate(180deg)' : 'rotate(0deg)',
            }}
          />
        </button>
      </div>
    </aside>
  );
}
