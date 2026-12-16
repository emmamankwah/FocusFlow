import { useNavigate } from 'react-router-dom'
import { useAuth } from '@/lib/AuthContext'
import { THEMES } from '@/lib/theme'

export function cx(...parts) {
  return parts.filter(Boolean).join(' ')
}

export const BTN =
  'inline-flex items-center justify-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-1.5 text-[0.78rem] font-semibold text-ink transition duration-150 hover:border-dim disabled:cursor-not-allowed disabled:opacity-45'

export const BTN_PRIMARY =
  'inline-flex items-center justify-center gap-1.5 rounded-lg border border-amber bg-amber px-3 py-1.5 text-[0.78rem] font-semibold text-white transition duration-150 hover:-translate-y-px hover:bg-amber/90 disabled:cursor-not-allowed disabled:opacity-45 disabled:hover:translate-y-0'

export const BTN_QUIET =
  'inline-flex items-center justify-center gap-1.5 rounded-lg border border-transparent bg-transparent px-2.5 py-1 text-[0.72rem] font-semibold text-dim transition hover:border-line hover:text-ink disabled:cursor-not-allowed disabled:opacity-45'

export function LogoutButton({ className = '', onNavigate }) {
  const navigate = useNavigate()
  const { logout } = useAuth()

  return (
    <button
      type="button"
      onClick={async () => {
        await logout()
        onNavigate?.()
        navigate('/login', { replace: true })
      }}
      className={cx(
        'group flex min-h-9 w-full items-center gap-2.5 rounded-lg border border-transparent px-2.5 py-2 text-left font-mono text-[0.63rem] tracking-[0.13em] text-dim uppercase transition duration-150 hover:border-[#dc2626]/40 hover:bg-[#dc2626]/10 hover:text-[#dc2626] focus-visible:ring-2 focus-visible:ring-[#dc2626]/40 focus-visible:outline-none',
        className,
      )}
    >
      <LogoutIcon className="h-3.5 w-3.5 shrink-0 text-dim/70 transition-colors group-hover:text-[#dc2626]" />
      <span className="min-w-0 flex-1 truncate">Log out</span>
    </button>
  )
}

export function BrandMark({ className = '' }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        'grid h-8 w-8 shrink-0 place-items-center rounded-[9px] bg-amber shadow-[0_10px_30px_-14px_rgba(47,69,255,0.55)]',
        className,
      )}
    >
      <span className="grid grid-cols-2 gap-[3px]">
        <span className="h-[3px] w-[3px] rounded-full bg-canvas" />
        <span className="h-[3px] w-[3px] rounded-full bg-canvas/70" />
        <span className="h-[3px] w-[3px] rounded-full bg-canvas/70" />
        <span className="h-[3px] w-[3px] rounded-full bg-canvas" />
      </span>
    </span>
  )
}

export function SectionLabel({ children, className = '' }) {
  return (
    <span
      className={cx(
        'font-mono text-[0.6rem] font-medium tracking-[0.18em] uppercase',
        className || 'text-dim',
      )}
    >
      {children}
    </span>
  )
}

export function ThemeSwitcher({ theme, onChange, className = '', compact = false }) {
  if (compact) {
    return (
      <div
        role="radiogroup"
        aria-label="Dashboard theme"
        className={cx(
          'flex items-center gap-1.5 rounded-lg border border-line/80 bg-surface/70 py-1 pr-1.5 pl-2',
          className,
        )}
      >
        <SectionLabel className="text-dim">Theme</SectionLabel>
        {THEMES.map((option) => {
          const active = option.id === theme
          return (
            <button
              key={option.id}
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={`${option.label} theme`}
              title={option.label}
              onClick={() => onChange(option.id)}
              className={cx(
                'h-5 w-5 shrink-0 rounded-full border transition',
                active
                  ? 'border-ink ring-2 ring-amber/45'
                  : 'border-line hover:border-dim',
              )}
              style={{
                background: `linear-gradient(135deg, ${option.swatch[0]} 0 50%, ${option.swatch[1]} 50% 100%)`,
              }}
            />
          )
        })}
      </div>
    )
  }

  return (
    <div className={cx('rounded-xl border border-line/80 bg-surface/70 p-2.5', className)}>
      <SectionLabel>Theme</SectionLabel>
      <div
        role="radiogroup"
        aria-label="Dashboard theme"
        className="mt-2 grid grid-cols-4 gap-1"
      >
        {THEMES.map((option) => {
          const active = option.id === theme
          return (
            <button
              key={option.id}
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={`${option.label} theme`}
              title={option.label}
              onClick={() => onChange(option.id)}
              className={cx(
                'flex flex-col items-center gap-1 rounded-lg border px-1 py-1.5 font-mono text-[0.5rem] tracking-[0.06em] uppercase transition',
                active
                  ? 'border-amber bg-amber/10 text-ink'
                  : 'border-transparent text-dim hover:border-line hover:text-ink',
              )}
            >
              <span
                aria-hidden="true"
                className="flex h-4 w-full overflow-hidden rounded-[3px] border border-line/70"
              >
                <i className="flex-1" style={{ backgroundColor: option.swatch[0] }} />
                <i className="flex-1" style={{ backgroundColor: option.swatch[1] }} />
              </span>
              {option.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}

export function Panel({ id, title, hint, action, children, className = '', ariaLabel }) {
  const showHeader = title || hint || action
  return (
    <section
      id={id}
      aria-labelledby={title ? `${id}-title` : undefined}
      aria-label={title ? undefined : ariaLabel}
      className={cx(
        'ffd-section relative rounded-2xl border border-line/80 bg-surface/80 p-5 shadow-[0_24px_60px_-45px_rgba(16,27,59,0.4)]',
        className,
      )}
    >
      {showHeader && (
        <div className="mb-4 flex shrink-0 flex-wrap items-baseline justify-between gap-x-3 gap-y-2">
          {title ? (
            <h2
              id={`${id}-title`}
              className="font-grotesk text-[1.02rem] font-bold tracking-[-0.01em] text-ink"
            >
              {title}
            </h2>
          ) : (
            <span />
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {hint && <SectionLabel>{hint}</SectionLabel>}
            {action}
          </div>
        </div>
      )}
      {children}
    </section>
  )
}

export function StatCard({ label, children, note, meter, className = '' }) {
  return (
    <div
      className={cx(
        'ff-stat rounded-2xl border border-line/80 bg-surface/80 p-4 shadow-[0_24px_60px_-50px_rgba(16,27,59,0.35)]',
        className,
      )}
    >
      <SectionLabel>{label}</SectionLabel>
      <div className="mt-1.5 font-grotesk text-[1.65rem] leading-tight font-bold tracking-[-0.02em] text-ink">
        {children}
      </div>
      {meter !== undefined && (
        <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-deck">
          <div
            className="h-full rounded-full bg-amber transition-[width] duration-500"
            style={{ width: `${Math.max(0, Math.min(100, meter))}%` }}
          />
        </div>
      )}
      {note && <div className="mt-1.5 text-[0.72rem] leading-snug text-dim">{note}</div>}
    </div>
  )
}

export function CheckIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="2.6"
    >
      <path d="m3.2 8.3 3.1 3.1 6.5-6.7" />
    </svg>
  )
}

export function MenuIcon({ open = false, className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.7"
    >
      {open ? (
        <path d="m3.5 3.5 9 9M12.5 3.5l-9 9" />
      ) : (
        <path d="M2.5 4.25h11M2.5 8h11M2.5 11.75h11" />
      )}
    </svg>
  )
}

export function SidebarIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <rect x="2" y="3" width="12" height="10" rx="1.6" />
      <path d="M6 3v10" />
    </svg>
  )
}

export function CalendarIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <rect x="2.5" y="3" width="11" height="9.5" rx="1.6" />
      <path d="M5 2v2M11 2v2M2.5 6h11" />
    </svg>
  )
}

export function ClipboardIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <rect x="4" y="3" width="8" height="10" rx="1.4" />
      <path d="M6 3V2.5h4V3M6.8 7.2h2.4M6.8 9.6h2.4" />
    </svg>
  )
}

export function ChartIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M3 12V5M6.5 12V7M10 12V4M13.5 12V9" />
    </svg>
  )
}

export function InboxIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M2.5 6.5h4l.8 1.2h3.4l.8-1.2h4V12a1.2 1.2 0 0 1-1.2 1.2H3.7A1.2 1.2 0 0 1 2.5 12V6.5Z" />
      <path d="M2.5 6.5 5 3h6l2.5 3.5" />
    </svg>
  )
}

export function SparkIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M8 1.8 9.4 6l4.2 1.4-4.2 1.4L8 13l-1.4-4.2L2.4 7.4 6.6 6 8 1.8Z" />
    </svg>
  )
}

export function SendIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M2.3 2.6 14 8 2.3 13.4l1.1-4.6 6.1-1.8-6.1-1.8-1.1-2.6Z" />
    </svg>
  )
}

export function HeartIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M8 13.2 3.6 8.9a2.7 2.7 0 0 1 3.8-3.8L8 5.7l.6-.6a2.7 2.7 0 0 1 3.8 3.8L8 13.2Z" />
    </svg>
  )
}

export function BellIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M5.2 10.6V7a2.8 2.8 0 0 1 5.6 0v3.6l1 1.4H4.2l1-1.4Z" />
      <path d="M6.7 13.5a1.4 1.4 0 0 0 2.6 0M8 2.4V1.7" />
    </svg>
  )
}

export function GearIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M6 2.4h4l.5 1.4 1.2.5 1.3-.7 1.5 2.2-.8 1.1v1.6l.8 1.1-1.5 2.2-1.3-.7-1.2.5-.5 1.4H6l-.5-1.4-1.2-.5-1.3.7L1.5 8.5l.8-1.1V5.8l-.8-1.1L3 2.5l1.3.7 1.2-.5.5-1.3Z" />
      <circle cx="8" cy="7.7" r="1.9" />
    </svg>
  )
}

export function LogoutIcon({ className = '' }) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.6"
    >
      <path d="M6.4 2.8H4.3a1.3 1.3 0 0 0-1.3 1.3v7.8a1.3 1.3 0 0 0 1.3 1.3h2.1" />
      <path d="M9.4 5.2 12.2 8l-2.8 2.8M12 8H6.6" />
    </svg>
  )
}
