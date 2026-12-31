const day = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`

/** Whether a chat was last used today, on the reader's own clock. */
export function isToday(iso: string, now = new Date()): boolean {
  return day(new Date(iso)) === day(now)
}

/** When a chat was last used: "14:12" today, "18 Dec" before that. */
export function chatWhen(iso: string, now = new Date()): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return isToday(iso, now)
    ? d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(d.getFullYear() !== now.getFullYear() && { year: 'numeric' }) })
}
