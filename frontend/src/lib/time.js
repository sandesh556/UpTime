/**
 * Format an ISO timestamp as a short relative-time string ("3m ago").
 * `now` (epoch ms) is injectable for testing; defaults to the current time.
 */
export function relativeTime(iso, now = Date.now()) {
  if (!iso) return '—'
  const seconds = Math.max(0, Math.floor((now - new Date(iso)) / 1000))
  if (seconds < 5) return 'just now'
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.floor(hours / 24)}d ago`
}
