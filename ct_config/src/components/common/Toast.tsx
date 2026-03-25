import { Check, X } from 'lucide-react';
import { useNotificationStore } from '../../store/notifications';
import type { Notification } from '../../store/notifications';

function ToastItem({ notification }: { notification: Notification }) {
  const removeNotification = useNotificationStore((s) => s.removeNotification);

  return (
    <div
      className="flex items-center"
      style={{
        background: 'var(--c-bg-card)',
        color: 'var(--c-text)',
        padding: '10px 20px',
        borderRadius: 10,
        fontSize: 13,
        fontWeight: 500,
        boxShadow: '0 8px 24px rgba(0,0,0,0.25)',
        border: '1px solid var(--c-border)',
        animation: 'slideUp 0.25s ease',
        gap: 10,
      }}
    >
      {notification.type === 'success' && (
        <span
          className="flex items-center justify-center shrink-0"
          style={{
            width: 18,
            height: 18,
            borderRadius: '50%',
            background: '#10b981',
          }}
        >
          <Check style={{ width: 12, height: 12, color: '#fff' }} />
        </span>
      )}
      <span className="flex-1">{notification.message}</span>
      <button
        onClick={() => removeNotification(notification.id)}
        style={{
          padding: 2,
          border: 'none',
          background: 'transparent',
          cursor: 'pointer',
          color: 'var(--c-text-label)',
          flexShrink: 0,
        }}
      >
        <X style={{ width: 14, height: 14 }} />
      </button>
    </div>
  );
}

export function ToastContainer() {
  const notifications = useNotificationStore((s) => s.notifications);

  if (notifications.length === 0) return null;

  return (
    <div
      style={{
        position: 'fixed',
        bottom: 24,
        right: 24,
        zIndex: 200,
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
        width: 380,
      }}
    >
      {notifications.map((n) => (
        <ToastItem key={n.id} notification={n} />
      ))}
    </div>
  );
}
