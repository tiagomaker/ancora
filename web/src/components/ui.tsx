import clsx from 'clsx'
import { CheckCircle2, CircleAlert, X } from 'lucide-react'
import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import type { DocumentStatus } from '../lib/api'

export function Spinner({ className }: { className?: string }) {
  return (
    <svg className={clsx('animate-spin', className ?? 'size-4')} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.2" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx('animate-pulse rounded bg-fathom-100', className)} />
}

/** Stages a document passes through, in order. Tick marks on the sounding line. */
const STAGES = [
  { at: 0, label: 'Queued' },
  { at: 5, label: 'Reading' },
  { at: 20, label: 'Indexing' },
  { at: 100, label: 'Ready' },
]

/**
 * The sounding line: a thin progress track with tick marks for each stage. The fill is
 * buoy yellow while working, kelp when done, rust on failure.
 */
export function SoundingLine({
  progress,
  status,
  uploading,
}: {
  progress: number
  status: DocumentStatus | 'uploading'
  uploading?: boolean
}) {
  const waiting = status === 'queued' && !uploading
  const fill = status === 'ready' ? 'bg-kelp' : status === 'failed' ? 'bg-rust' : 'bg-buoy'
  return (
    <div
      className="relative h-1.5 w-full overflow-hidden rounded-full bg-fathom-100"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={waiting ? undefined : progress}
    >
      {waiting ? (
        <div className="animate-sweep absolute inset-y-0 w-2/5 rounded-full bg-buoy/70" />
      ) : (
        <div
          className={clsx('absolute inset-y-0 left-0 rounded-full transition-[width] duration-500 ease-out', fill)}
          style={{ width: `${Math.max(progress, status === 'failed' ? 100 : 2)}%` }}
        />
      )}
      {STAGES.slice(1, -1).map((s) => (
        <span key={s.at} className="absolute inset-y-0 w-px bg-white/90" style={{ left: `${s.at}%` }} aria-hidden />
      ))}
    </div>
  )
}

export function StatusText({ status, stage, error }: { status: DocumentStatus; stage: string; error?: string | null }) {
  if (status === 'ready')
    return (
      <span className="inline-flex items-center gap-1 text-kelp">
        <CheckCircle2 className="size-3.5" /> Ready to answer
      </span>
    )
  if (status === 'failed')
    return (
      <span className="inline-flex items-center gap-1 text-rust" title={error ?? undefined}>
        <CircleAlert className="size-3.5" /> {error ? truncate(error, 90) : 'Failed'}
      </span>
    )
  if (status === 'queued') return <span className="text-muted">Waiting in queue</span>
  return <span className="text-ink first-letter:uppercase">{stage}</span>
}

function truncate(text: string, n: number) {
  return text.length > n ? text.slice(0, n - 1) + '…' : text
}

export function EmptyState({
  icon,
  title,
  children,
  action,
}: {
  icon: ReactNode
  title: string
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center rounded-[var(--radius-panel)] border border-dashed border-line px-6 py-14 text-center">
      <div className="mb-3 text-fathom-700">{icon}</div>
      <h3 className="text-base font-semibold">{title}</h3>
      {children && <p className="mt-1 max-w-md text-sm text-muted">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

/** Button for the next page of an infinite query; renders nothing on the last page. */
export function LoadMore({
  query,
}: {
  query: { hasNextPage: boolean; isFetchingNextPage: boolean; isFetchNextPageError: boolean; fetchNextPage: () => unknown }
}) {
  if (!query.hasNextPage) return null
  return (
    <div className="flex flex-col items-center gap-1 p-3">
      {query.isFetchNextPageError && <p className="text-sm text-rust">Couldn't load more. Try again.</p>}
      <button className="btn-quiet text-sm" onClick={() => query.fetchNextPage()} disabled={query.isFetchingNextPage}>
        {query.isFetchingNextPage && <Spinner />} Load more
      </button>
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="hint block">{hint}</span>}
    </label>
  )
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div
      className="fixed inset-0 z-40 flex items-start justify-center bg-fathom-950/40 p-4 pt-[12vh]"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
      onKeyDown={(e) => e.key === 'Escape' && onClose()}
    >
      <div role="dialog" aria-modal aria-label={title} className="w-full max-w-lg rounded-[var(--radius-panel)] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <h2 className="font-semibold">{title}</h2>
          <button className="btn-quiet -mr-2 px-2" onClick={onClose} aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  )
}

// --- Toasts ------------------------------------------------------------------------------

interface Toast {
  id: number
  kind: 'ok' | 'error'
  text: string
}
const ToastContext = createContext<(kind: Toast['kind'], text: string) => void>(() => {})

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((kind: Toast['kind'], text: string) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, kind, text }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'error' ? 7000 : 3500)
  }, [])
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-80 flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={clsx(
              'pointer-events-auto flex items-start gap-2 rounded-[var(--radius-control)] px-3.5 py-2.5 text-sm shadow-lg',
              t.kind === 'ok' ? 'bg-fathom-900 text-white' : 'bg-rust text-white',
            )}
          >
            {t.kind === 'ok' ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-buoy" /> : <CircleAlert className="mt-0.5 size-4 shrink-0" />}
            <span>{t.text}</span>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export const useToast = () => useContext(ToastContext)
