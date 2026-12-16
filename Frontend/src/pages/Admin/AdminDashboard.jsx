import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import usePageTitle from '@/lib/usePageTitle'
import { useAuth } from '@/lib/AuthContext'
import { useTheme } from '@/lib/theme'
import { adminApi } from '@/lib/adminApi'
import '../Dashboard/dashboard.css'
import { userFullName, userInitials } from '../Dashboard/data.js'
import {
  BTN,
  BTN_PRIMARY,
  BTN_QUIET,
  BrandMark,
  CalendarIcon,
  ChartIcon,
  LogoutButton,
  MenuIcon,
  Panel,
  SectionLabel,
  SendIcon,
  ThemeSwitcher,
  cx,
} from '../Dashboard/ui.jsx'

const USER_TYPE_LABELS = {
  student: 'Student',
  working_professional: 'Working professional',
  both: 'Student & professional',
  other: 'Other',
}

const STATUS_LABELS = {
  open: 'Open',
  scheduled: 'Scheduled',
  in_progress: 'In progress',
  done: 'Completed',
  archived: 'Archived',
}

const KIND_LABELS = {
  focus: 'Focus',
  break: 'Break',
  rest: 'Rest',
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function formatShortDate(iso) {
  if (!iso) return '—'
  const date = new Date(iso.length === 10 ? `${iso}T12:00:00Z` : iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}

function KpiCard({ label, value, sub, accent = 'amber' }) {
  const accentBar = {
    amber: 'bg-amber',
    cyan: 'bg-cyan',
    coral: 'bg-coral',
  }[accent] || 'bg-amber'

  return (
    <div className="relative overflow-hidden rounded-2xl border border-line/80 bg-surface/85 p-4">
      <span aria-hidden="true" className={cx('absolute inset-x-4 top-0 h-0.5 rounded-full opacity-75', accentBar)} />
      <SectionLabel>{label}</SectionLabel>
      <div className="ffd-nums mt-2 font-grotesk text-[1.55rem] leading-none font-bold tracking-[-0.03em] text-ink sm:text-[1.75rem]">
        {value}
      </div>
      {sub && <p className="mt-2 text-[0.72rem] leading-snug text-dim">{sub}</p>}
    </div>
  )
}

function TrendBarChart({ data, valueKey, unit = '', color = 'var(--color-amber)', ariaLabel }) {
  const maxVal = Math.max(1, ...data.map((d) => Number(d[valueKey]) || 0))
  const width = 460
  const height = 175
  const padL = 32
  const padR = 10
  const padT = 18
  const padB = 28
  const plotW = width - padL - padR
  const plotH = height - padT - padB
  const slot = plotW / Math.max(1, data.length)
  const barW = Math.max(6, Math.min(20, slot * 0.58))
  const labelEvery = data.length > 16 ? 4 : data.length > 10 ? 2 : 1

  const yFor = (val) => padT + plotH * (1 - Math.min(val, maxVal) / maxVal)
  const ticks = [0, Number((maxVal / 2).toFixed(1)), Number(maxVal.toFixed(1))]

  return (
    <div className="ffd-chart-wrap overflow-x-auto pb-1">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="ffd-chart h-auto w-full min-w-[280px]"
        role="img"
        aria-label={ariaLabel}
      >
        {ticks.map((tick, idx) => (
          <g key={idx}>
            <line
              className="ffd-chart-grid"
              x1={padL}
              y1={yFor(tick)}
              x2={width - padR}
              y2={yFor(tick)}
            />
            <text
              className="ffd-chart-label"
              x={padL - 6}
              y={yFor(tick) + 3}
              textAnchor="end"
            >
              {tick}
            </text>
          </g>
        ))}

        {data.map((entry, idx) => {
          const val = Number(entry[valueKey]) || 0
          const x = padL + idx * slot + (slot - barW) / 2
          const y = yFor(val)
          const h = Math.max(0, padT + plotH - y)
          const showLabel =
            idx === data.length - 1 ||
            (idx % labelEvery === 0 && data.length - 1 - idx >= Math.ceil(labelEvery / 2))
          return (
            <g key={entry.date}>
              <rect
                x={x}
                y={y}
                width={barW}
                height={h}
                rx="2.5"
                fill={color}
                fillOpacity={val > 0 ? 0.9 : 0.14}
              >
                <title>{`${formatShortDate(entry.date)}: ${val}${unit}`}</title>
              </rect>
              {val > 0 && data.length <= 14 && (
                <text
                  className="ffd-chart-value"
                  x={x + barW / 2}
                  y={Math.max(padT - 3, y - 4)}
                  textAnchor="middle"
                >
                  {val}
                </text>
              )}
              {showLabel && (
                <text
                  className="ffd-chart-label"
                  x={x + barW / 2}
                  y={height - 8}
                  textAnchor="middle"
                >
                  {formatShortDate(entry.date)}
                </text>
              )}
            </g>
          )
        })}
      </svg>
    </div>
  )
}

function BreakdownBars({ items, labelMap, emptyText }) {
  const total = items.reduce((sum, item) => sum + (item.count || 0), 0)
  if (!items.length || total === 0) {
    return <p className="text-[0.8rem] text-dim">{emptyText}</p>
  }

  return (
    <div className="space-y-3">
      {items.map((item) => {
        const key = item.userType || item.status || item.kind || 'unknown'
        const pct = Math.round((item.count / total) * 100)
        return (
          <div key={key}>
            <div className="flex items-center justify-between gap-2 text-[0.78rem]">
              <span className="font-medium text-ink">{labelMap[key] || key}</span>
              <span className="ffd-nums font-mono text-[0.66rem] text-dim">
                {item.count} ({pct}%)
              </span>
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-deck">
              <div
                className="h-full rounded-full bg-amber transition-[width] duration-500"
                style={{ width: `${Math.max(3, pct)}%` }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}

function HealthPill({ label, status, detail }) {
  const ok = status === 'ok' || status === true
  const tone = ok
    ? 'border-cyan/30 bg-cyan/10 text-cyan'
    : status === 'disabled'
      ? 'border-line bg-deck text-dim'
      : 'border-coral/30 bg-coral/10 text-coral'

  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-line/70 bg-deck/35 px-3 py-2.5">
      <div className="min-w-0">
        <div className="text-[0.8rem] font-semibold text-ink">{label}</div>
        {detail && <div className="text-[0.7rem] text-dim">{detail}</div>}
      </div>
      <span
        className={cx(
          'shrink-0 rounded-lg border px-2 py-0.5 font-mono text-[0.58rem] font-semibold tracking-[0.1em] uppercase',
          tone,
        )}
      >
        {typeof status === 'boolean' ? (status ? 'Enabled' : 'Disabled') : status}
      </span>
    </div>
  )
}

export default function AdminDashboard() {
  usePageTitle('Admin Analytics — FocusFlow')

  const { user } = useAuth()
  const [theme, setTheme] = useTheme()
  const queryClient = useQueryClient()
  const [days, setDays] = useState(14)
  const [search, setSearch] = useState('')
  const [navOpen, setNavOpen] = useState(false)
  const [toast, setToast] = useState('')
  const toastTimer = useRef(null)

  const showToast = useCallback((message) => {
    setToast(message)
    clearTimeout(toastTimer.current)
    toastTimer.current = setTimeout(() => setToast(''), 2800)
  }, [])

  useEffect(() => () => clearTimeout(toastTimer.current), [])

  useEffect(() => {
    if (!navOpen) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setNavOpen(false)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [navOpen])

  const analyticsQuery = useQuery({
    queryKey: ['admin', 'analytics', days],
    queryFn: () => adminApi.getAnalytics(days),
    staleTime: 15_000,
  })

  const roleMutation = useMutation({
    mutationFn: ({ userId, role }) => adminApi.updateUserRole(userId, role),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['admin', 'analytics'] })
      showToast(`Updated @${updated.username} role to ${updated.role}.`)
    },
    onError: (error) => {
      showToast(error?.message || 'Could not update user role.')
    },
  })

  const data = analyticsQuery.data
  const overview = data?.overview
  const trend = data?.dailyTrend ?? []
  const health = data?.systemHealth
  const jobs = data?.ingestionJobs

  const filteredUsers = useMemo(() => {
    const list = data?.recentUsers ?? []
    const q = search.trim().toLowerCase()
    if (!q) return list
    return list.filter(
      (u) =>
        `${u.firstName} ${u.lastName}`.toLowerCase().includes(q) ||
        (u.username || '').toLowerCase().includes(q) ||
        (u.email || '').toLowerCase().includes(q) ||
        (u.role || '').toLowerCase().includes(q),
    )
  }, [data?.recentUsers, search])

  return (
    <div
      id="admin-dashboard"
      data-theme={theme}
      className="ff-product ff-dashboard ff-app relative min-h-screen bg-canvas font-sans text-ink"
    >
      <div aria-hidden="true" className="pointer-events-none fixed inset-0">
        <div className="absolute -top-40 -left-32 h-[520px] w-[520px] rounded-full bg-amber/[0.06] blur-3xl" />
        <div className="absolute top-1/4 -right-40 h-[420px] w-[420px] rounded-full bg-cyan/[0.05] blur-3xl" />
        <div className="ffd-grid-bg absolute inset-0" />
      </div>

      {navOpen && (
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={() => setNavOpen(false)}
          className="fixed inset-0 z-30 h-full w-full cursor-default bg-inkwell/35 backdrop-blur-sm lg:hidden"
        />
      )}

      <div className="relative mx-auto w-full max-w-[1380px] px-4 py-5 sm:px-6 lg:grid lg:grid-cols-[220px_minmax(0,1fr)] lg:items-start lg:gap-8 lg:px-8 lg:py-8">
        <aside
          id="ff-admin-nav"
          aria-label="Admin navigation"
          className={cx(
            'fixed top-0 bottom-0 left-0 z-40 flex w-[min(280px,84vw)] flex-col border-r border-line/80 bg-canvas p-5 shadow-[0_24px_60px_-25px_rgba(16,27,59,0.35)] lg:sticky lg:top-8 lg:z-auto lg:h-[calc(100dvh-4rem)] lg:w-full lg:border-r-0 lg:bg-transparent lg:p-0 lg:shadow-none',
            !navOpen && 'hidden lg:flex',
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <Link to="/" onClick={() => setNavOpen(false)} className="inline-flex items-center gap-2.5">
              <BrandMark />
              <span className="font-grotesk text-[1.05rem] font-bold tracking-[-0.02em] text-ink">
                Focus<span className="text-amber">Flow</span>
              </span>
            </Link>
            <button
              type="button"
              onClick={() => setNavOpen(false)}
              aria-label="Close admin menu"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-surface text-ink lg:hidden"
            >
              <MenuIcon open className="h-4 w-4" />
            </button>
          </div>

          <span className="mt-3 inline-flex w-fit rounded-md border border-amber/30 bg-amber/10 px-2 py-0.5 font-mono text-[0.55rem] font-semibold tracking-[0.14em] text-amber uppercase">
            Admin console
          </span>

          <nav className="mt-5 flex flex-col gap-1">
            <Link
              to="/admin"
              onClick={() => setNavOpen(false)}
              aria-current="page"
              className="flex min-h-9 items-center gap-2.5 rounded-lg border border-amber/25 bg-amber/10 px-2.5 py-2 font-mono text-[0.63rem] tracking-[0.13em] text-amber uppercase"
            >
              <ChartIcon className="h-3.5 w-3.5 shrink-0" />
              <span>Platform analytics</span>
            </Link>
            <Link
              to="/dashboard"
              onClick={() => setNavOpen(false)}
              className="flex min-h-9 items-center gap-2.5 rounded-lg border border-transparent px-2.5 py-2 font-mono text-[0.63rem] tracking-[0.13em] text-dim uppercase transition hover:border-line/70 hover:bg-deck/60 hover:text-ink"
            >
              <CalendarIcon className="h-3.5 w-3.5 shrink-0" />
              <span>User dashboard</span>
            </Link>
            <Link
              to="/ai-planner"
              onClick={() => setNavOpen(false)}
              className="flex min-h-9 items-center gap-2.5 rounded-lg border border-transparent px-2.5 py-2 font-mono text-[0.63rem] tracking-[0.13em] text-dim uppercase transition hover:border-line/70 hover:bg-deck/60 hover:text-ink"
            >
              <SendIcon className="h-3.5 w-3.5 shrink-0" />
              <span>AI planner</span>
            </Link>
          </nav>

          <div className="mt-auto border-t border-line/60 pt-4">
            <div className="flex items-center gap-2.5 rounded-xl border border-line/80 bg-surface/70 p-2.5">
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-amber/30 bg-amber/10 font-grotesk text-[0.7rem] font-bold text-amber">
                {userInitials(user)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[0.78rem] font-semibold text-ink">
                  {userFullName(user)}
                </span>
                <span className="block font-mono text-[0.54rem] tracking-[0.14em] text-amber uppercase">
                  Administrator
                </span>
              </span>
            </div>
            <LogoutButton className="mt-2" onNavigate={() => setNavOpen(false)} />
          </div>
        </aside>

        <main className="min-w-0 space-y-5">
          <header className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setNavOpen(true)}
                aria-expanded={navOpen}
                aria-controls="ff-admin-nav"
                aria-label="Open admin navigation"
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-ink lg:hidden"
              >
                <MenuIcon open={navOpen} className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <SectionLabel className="text-amber/85">System overview</SectionLabel>
                <h1 className="mt-1 font-grotesk text-[1.65rem] leading-tight font-bold tracking-[-0.03em] text-ink sm:text-[2.15rem]">
                  Admin Analytics
                </h1>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div
                role="group"
                aria-label="Analytics time range"
                className="inline-flex rounded-lg border border-line bg-surface p-0.5"
              >
                {[7, 14, 30].map((windowVal) => (
                  <button
                    key={windowVal}
                    type="button"
                    onClick={() => setDays(windowVal)}
                    aria-pressed={days === windowVal}
                    className={cx(
                      'rounded-md px-2.5 py-1 font-mono text-[0.6rem] font-semibold tracking-[0.1em] uppercase transition',
                      days === windowVal ? 'bg-amber text-white' : 'text-dim hover:text-ink',
                    )}
                  >
                    {windowVal}d
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => analyticsQuery.refetch()}
                disabled={analyticsQuery.isFetching}
                className={BTN}
              >
                {analyticsQuery.isFetching ? 'Refreshing…' : 'Refresh'}
              </button>
              <ThemeSwitcher theme={theme} onChange={setTheme} compact />
            </div>
          </header>

          {analyticsQuery.error && (
            <div
              role="alert"
              className="rounded-xl border border-coral/30 bg-coral/10 px-4 py-3 text-[0.82rem] text-coral"
            >
              {analyticsQuery.error.message || 'Could not load admin analytics.'}
            </div>
          )}

          {analyticsQuery.isLoading ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
              {Array.from({ length: 6 }).map((_, idx) => (
                <div
                  key={idx}
                  className="h-28 animate-pulse rounded-2xl border border-line/70 bg-surface/60"
                />
              ))}
            </div>
          ) : overview ? (
            <>
              <section
                aria-label="Platform KPIs"
                className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6"
              >
                <KpiCard
                  label="Total users"
                  value={overview.totalUsers}
                  sub={`+${overview.newUsersLast7d} in 7d · ${overview.pendingRegistrations} pending`}
                  accent="amber"
                />
                <KpiCard
                  label="Active sessions"
                  value={overview.activeSessions}
                  sub={`${overview.adminCount} admin${overview.adminCount === 1 ? '' : 's'}`}
                  accent="cyan"
                />
                <KpiCard
                  label="Tasks"
                  value={overview.totalTasks}
                  sub={`${overview.taskCompletionRate}% done (${overview.completedTasks})`}
                  accent="amber"
                />
                <KpiCard
                  label="Focus logged"
                  value={`${overview.totalFocusHours} h`}
                  sub={`${overview.focusHoursLast7d} h in last 7d`}
                  accent="cyan"
                />
                <KpiCard
                  label="Documents"
                  value={overview.totalDocuments}
                  sub={`${overview.readyDocuments} ready · ${overview.totalChunks} chunks`}
                  accent="amber"
                />
                <KpiCard
                  label="Worker queue"
                  value={jobs ? jobs.queued + jobs.running : 0}
                  sub={
                    jobs
                      ? `${jobs.succeeded} ok · ${jobs.failed} failed`
                      : 'Idle'
                  }
                  accent={jobs && jobs.failed > 0 ? 'coral' : 'cyan'}
                />
              </section>

              <section className="grid gap-5 xl:grid-cols-2">
                <Panel
                  id="sec-admin-focus-trend"
                  title="Platform focus hours"
                  hint={`Past ${days} days`}
                >
                  <TrendBarChart
                    data={trend}
                    valueKey="focusHours"
                    unit=" h"
                    color="var(--color-amber)"
                    ariaLabel={`Daily platform focus hours over the past ${days} days`}
                  />
                </Panel>
                <Panel
                  id="sec-admin-signup-trend"
                  title="New user signups"
                  hint={`Past ${days} days`}
                >
                  <TrendBarChart
                    data={trend}
                    valueKey="signups"
                    unit=" users"
                    color="var(--color-cyan)"
                    ariaLabel={`Daily user signups over the past ${days} days`}
                  />
                </Panel>
              </section>

              <section className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
                <Panel id="sec-admin-user-types" title="Users by profile" hint="Distribution">
                  <BreakdownBars
                    items={data.usersByType ?? []}
                    labelMap={USER_TYPE_LABELS}
                    emptyText="No registered users yet."
                  />
                </Panel>

                <Panel id="sec-admin-tasks" title="Tasks & schedule blocks" hint="Workload">
                  <BreakdownBars
                    items={data.tasksByStatus ?? []}
                    labelMap={STATUS_LABELS}
                    emptyText="No tasks created yet."
                  />
                  <div className="mt-4 border-t border-line/60 pt-3">
                    <SectionLabel>Schedule blocks ({overview.totalBlocks})</SectionLabel>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {(data.blocksByKind ?? []).map((item) => (
                        <span
                          key={item.kind}
                          className="rounded-lg border border-line bg-deck/50 px-2 py-1 font-mono text-[0.62rem] text-ink"
                        >
                          {KIND_LABELS[item.kind] || item.kind}: <b>{item.count}</b>
                        </span>
                      ))}
                    </div>
                  </div>
                </Panel>

                <Panel
                  id="sec-admin-health"
                  title="System health & storage"
                  hint="Live checks"
                  className="md:col-span-2 xl:col-span-1"
                >
                  <div className="space-y-2.5">
                    <HealthPill
                      label="PostgreSQL"
                      status={health?.postgres || 'unknown'}
                      detail="Primary relational & pgvector store"
                    />
                    <HealthPill
                      label="Redis / Key Value"
                      status={health?.redis || 'unknown'}
                      detail="Auth & AI sliding-window rate limits"
                    />
                    <HealthPill
                      label="Document uploads"
                      status={health?.uploadsEnabled ? 'ok' : 'disabled'}
                      detail={`${formatBytes(overview.totalDocumentBytes)} stored across ${overview.totalDocuments} docs`}
                    />
                    <div className="rounded-xl border border-line/70 bg-deck/35 px-3 py-2.5 text-[0.74rem] text-dim">
                      <div className="font-semibold text-ink">AI response cache</div>
                      <div className="ffd-nums mt-1 font-mono text-[0.64rem]">
                        {health?.cacheEntries ?? 0} entries · {health?.cacheHits ?? 0} hits ·{' '}
                        {health?.cacheMisses ?? 0} misses
                      </div>
                    </div>
                  </div>
                </Panel>
              </section>

              <Panel
                id="sec-admin-users"
                title="Users directory"
                hint={`${filteredUsers.length} shown`}
                action={
                  <input
                    type="search"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Filter users…"
                    aria-label="Filter users"
                    className="h-8 w-full rounded-lg border border-line bg-canvas/70 px-2.5 text-[0.78rem] text-ink outline-none focus:border-amber/60 sm:w-52"
                  />
                }
              >
                {filteredUsers.length === 0 ? (
                  <p className="py-4 text-center text-[0.82rem] text-dim">
                    No users match your filter.
                  </p>
                ) : (
                  <>
                    {/* Mobile stacked cards */}
                    <div className="space-y-2.5 md:hidden">
                      {filteredUsers.map((entry) => {
                        const isSelf = entry.id === user?.id
                        const nextRole = entry.role === 'admin' ? 'user' : 'admin'
                        return (
                          <div
                            key={entry.id}
                            className="rounded-xl border border-line/70 bg-deck/30 p-3"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0">
                                <div className="truncate text-[0.84rem] font-semibold text-ink">
                                  {entry.firstName} {entry.lastName}
                                </div>
                                <div className="truncate font-mono text-[0.62rem] text-dim">
                                  @{entry.username} · {entry.email}
                                </div>
                              </div>
                              <span
                                className={cx(
                                  'shrink-0 rounded-md border px-1.5 py-0.5 font-mono text-[0.54rem] uppercase',
                                  entry.role === 'admin'
                                    ? 'border-amber/30 bg-amber/10 text-amber'
                                    : 'border-line bg-surface text-dim',
                                )}
                              >
                                {entry.role}
                              </span>
                            </div>
                            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[0.6rem] text-dim">
                              <span>{USER_TYPE_LABELS[entry.userType] || entry.userType}</span>
                              <span>{entry.taskCount} tasks</span>
                              <span>{entry.documentCount} docs</span>
                              <span>{entry.activeSessions} sessions</span>
                            </div>
                            {!isSelf && (
                              <div className="mt-2.5 flex justify-end">
                                <button
                                  type="button"
                                  disabled={roleMutation.isPending}
                                  onClick={() =>
                                    roleMutation.mutate({ userId: entry.id, role: nextRole })
                                  }
                                  className={BTN_QUIET}
                                >
                                  {entry.role === 'admin' ? 'Revoke admin' : 'Make admin'}
                                </button>
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>

                    {/* Tablet/Desktop table */}
                    <div className="hidden overflow-x-auto md:block">
                      <table className="w-full min-w-[680px] border-collapse text-left text-[0.8rem]">
                        <thead>
                          <tr className="border-b border-line/80 font-mono text-[0.58rem] tracking-[0.12em] text-dim uppercase">
                            <th className="py-2 pr-3 font-medium">User</th>
                            <th className="px-3 py-2 font-medium">Profile</th>
                            <th className="px-3 py-2 font-medium">Tasks</th>
                            <th className="px-3 py-2 font-medium">Docs</th>
                            <th className="px-3 py-2 font-medium">Sessions</th>
                            <th className="px-3 py-2 font-medium">Role</th>
                            <th className="py-2 pl-3 text-right font-medium">Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredUsers.map((entry) => {
                            const isSelf = entry.id === user?.id
                            const nextRole = entry.role === 'admin' ? 'user' : 'admin'
                            return (
                              <tr
                                key={entry.id}
                                className="border-b border-line/50 last:border-b-0"
                              >
                                <td className="py-2.5 pr-3">
                                  <div className="font-semibold text-ink">
                                    {entry.firstName} {entry.lastName}
                                  </div>
                                  <div className="font-mono text-[0.64rem] text-dim">
                                    @{entry.username} · {entry.email}
                                  </div>
                                </td>
                                <td className="px-3 py-2.5 text-dim">
                                  {USER_TYPE_LABELS[entry.userType] || entry.userType}
                                </td>
                                <td className="ffd-nums px-3 py-2.5 font-mono text-[0.72rem] text-ink">
                                  {entry.completedTaskCount}/{entry.taskCount}
                                </td>
                                <td className="ffd-nums px-3 py-2.5 font-mono text-[0.72rem] text-ink">
                                  {entry.documentCount}
                                </td>
                                <td className="ffd-nums px-3 py-2.5 font-mono text-[0.72rem] text-ink">
                                  {entry.activeSessions}
                                </td>
                                <td className="px-3 py-2.5">
                                  <span
                                    className={cx(
                                      'inline-flex rounded-md border px-2 py-0.5 font-mono text-[0.56rem] font-semibold uppercase',
                                      entry.role === 'admin'
                                        ? 'border-amber/30 bg-amber/10 text-amber'
                                        : 'border-line bg-deck text-dim',
                                    )}
                                  >
                                    {entry.role}
                                  </span>
                                </td>
                                <td className="py-2.5 pl-3 text-right">
                                  {isSelf ? (
                                    <span className="font-mono text-[0.58rem] text-dim uppercase">
                                      You
                                    </span>
                                  ) : (
                                    <button
                                      type="button"
                                      disabled={roleMutation.isPending}
                                      onClick={() =>
                                        roleMutation.mutate({ userId: entry.id, role: nextRole })
                                      }
                                      className={entry.role === 'admin' ? BTN_QUIET : BTN_PRIMARY}
                                    >
                                      {entry.role === 'admin' ? 'Revoke' : 'Promote'}
                                    </button>
                                  )}
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </Panel>
            </>
          ) : null}
        </main>
      </div>

      <div
        role="status"
        aria-live="polite"
        className={cx(
          'ffd-toast fixed bottom-5 left-1/2 z-50 w-[92vw] max-w-[420px] -translate-x-1/2 rounded-xl border border-amber/30 bg-surface px-4 py-3 text-center text-[0.8rem] font-medium text-ink shadow-[0_22px_70px_-30px_rgba(16,27,59,0.35)]',
          toast ? 'translate-y-0 opacity-100' : 'pointer-events-none translate-y-2 opacity-0',
        )}
      >
        {toast}
      </div>
    </div>
  )
}
