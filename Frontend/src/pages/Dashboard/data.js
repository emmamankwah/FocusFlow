export const STORAGE_KEY = 'focusflow-dashboard-v1'
export const FOCUS_GOAL_HOURS = 4
export const WEEKLY_GOAL_HOURS = 25

export const navGroups = ['Plan', 'Insights', 'Account']

export const sections = [
  { id: 'sec-work', label: 'Work Inbox', icon: 'inbox', group: 'Plan' },
  { id: 'sec-focus', label: 'Today', icon: 'calendar', group: 'Plan' },
  { id: 'sec-ai', label: 'Suggestions', icon: 'spark', group: 'Insights' },
  { id: 'sec-deadlines', label: 'Deadlines', icon: 'clipboard', group: 'Insights' },
  { id: 'sec-wellbeing', label: 'Wellbeing', icon: 'heart', group: 'Insights' },
  { id: 'sec-progress', label: 'Progress', icon: 'chart', group: 'Insights' },
  { id: 'sec-chat', label: 'Planner chat', icon: 'send', group: 'Account', to: '/ai-planner' },
  { id: 'sec-notes', label: 'Notifications', icon: 'bell', group: 'Account' },
  { id: 'sec-settings', label: 'Settings', icon: 'gear', group: 'Account' },
]

export const typeName = { class: 'Class', focus: 'Focus', break: 'Break', rest: 'Rest' }

export const riskStyles = {
  high: { pill: 'border-coral/25 bg-coral/15 text-coral', bar: 'bg-coral' },
  med: { pill: 'border-amber/25 bg-amber/15 text-amber', bar: 'bg-amber' },
  low: { pill: 'border-cyan/25 bg-cyan/15 text-cyan', bar: 'bg-cyan' },
}

export function addDays(date, n) {
  const d = new Date(date)
  d.setDate(d.getDate() + n)
  return d
}

export function dayKey(date = new Date()) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function fmtDate(date) {
  return date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
}

export function fmtLongDate(date) {
  return date.toLocaleDateString('en-GB', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
}

export function fmtWeekday(date) {
  return date.toLocaleDateString('en-GB', { weekday: 'short' })
}

export function greeting(date = new Date(), name = '') {
  const h = date.getHours()
  const salutation = h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
  return name ? `${salutation}, ${name}` : salutation
}

export function userFirstName(user) {
  return user?.firstName?.trim() || user?.username?.trim() || 'there'
}

export function userFullName(user) {
  const full = [user?.firstName, user?.lastName].filter(Boolean).join(' ').trim()
  return full || user?.username?.trim() || 'Your account'
}

export function userInitials(user) {
  const first = user?.firstName?.[0] || user?.username?.[0] || 'F'
  const last = user?.lastName?.[0] || user?.username?.[1] || ''
  return `${first}${last}`.toUpperCase()
}

export function formatClock(totalSeconds) {
  const m = Math.floor(totalSeconds / 60)
  const s = totalSeconds % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

export function riskLevel(p) {
  return p >= 60 ? 'high' : p >= 35 ? 'med' : 'low'
}

export function riskLabel(p) {
  return { high: 'High risk', med: 'Medium risk', low: 'Low risk' }[riskLevel(p)]
}

// Only UI preferences are stored locally now; tasks, blocks, and progress
// come from the planner API. Scoped per user so switching accounts never leaks
// dismissed suggestions or read notification markers.
function boardStorageKey(userId) {
  return userId ? `${STORAGE_KEY}:${userId}` : STORAGE_KEY
}

export function loadBoard(userId) {
  const fresh = { sugs: {}, read: {} }
  try {
    const raw = localStorage.getItem(boardStorageKey(userId))
    if (!raw) return fresh
    const saved = JSON.parse(raw)
    if (!saved || typeof saved !== 'object') return fresh
    return {
      sugs: saved.sugs && typeof saved.sugs === 'object' ? saved.sugs : {},
      read: saved.read && typeof saved.read === 'object' ? saved.read : {},
    }
  } catch {
    return fresh
  }
}

export function saveBoard(board, date = new Date(), userId) {
  try {
    localStorage.setItem(
      boardStorageKey(userId),
      JSON.stringify({ day: dayKey(date), sugs: board.sugs, read: board.read }),
    )
  } catch {
    // Local-only UI state; storage can be unavailable.
  }
}
