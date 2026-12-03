import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { BookOpen, Library, LogOut, Plug, Plus } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { api, PROVIDER_LABELS, type Collection, type ServerInfo } from '../lib/api'
import { Skeleton } from './ui'

export function Logo({ dark }: { dark?: boolean }) {
  return (
    <span className={clsx('inline-flex items-center gap-2.5 text-lg font-semibold tracking-tight', dark ? 'text-fathom-900' : 'text-white')}>
      <svg viewBox="0 0 32 32" className="size-7" aria-hidden>
        <rect width="32" height="32" rx="7" fill={dark ? '#0E2A3B' : '#163A50'} />
        <path d="M16 7v16M11 11h10M8 18c0 4 3.6 6.5 8 6.5s8-2.5 8-6.5" fill="none" stroke="#F2B705" strokeWidth="2.4" strokeLinecap="round" />
        <circle cx="16" cy="7" r="2" fill="#F2B705" />
      </svg>
      Ancora
    </span>
  )
}

function ServerFooter({ info }: { info: ServerInfo }) {
  const provider = info.llm.default_provider
  const status = info.llm.providers[provider]
  return (
    <p className="mt-3 px-2.5 text-[12px] text-fathom-300/70" title={`Embeddings: ${info.embeddings.model}`}>
      v{info.version}, answers by{' '}
      {provider === 'extractive' ? 'offline mode' : status.default_model}
      {!status.configured && <span className="block text-buoy">No API key set for {PROVIDER_LABELS[provider]}</span>}
    </p>
  )
}

export function Sidebar({ info, onSignOut }: { info?: ServerInfo; onSignOut: () => void }) {
  const collections = useQuery({ queryKey: ['collections'], queryFn: () => api<Collection[]>('/v1/collections') })

  const link = ({ isActive }: { isActive: boolean }) =>
    clsx(
      'flex items-center gap-2.5 rounded-[var(--radius-control)] px-2.5 py-1.5 text-sm transition-colors',
      isActive ? 'bg-fathom-800 text-white' : 'text-fathom-300 hover:bg-fathom-800/60 hover:text-white',
    )

  return (
    <aside className="flex w-64 shrink-0 flex-col bg-fathom-900 px-3 py-4 max-md:hidden">
      <NavLink to="/" className="px-2 pb-5">
        <Logo />
      </NavLink>

      <NavLink to="/" end className={link}>
        <Library className="size-4" /> Knowledge bases
      </NavLink>

      <div className="mt-4 mb-1 flex items-center justify-between px-2.5">
        <span className="text-xs font-medium text-fathom-300/80">Yours</span>
        <NavLink to="/?new=1" className="rounded p-0.5 text-fathom-300 hover:text-white" aria-label="New knowledge base">
          <Plus className="size-4" />
        </NavLink>
      </div>
      <nav className="-mx-1 flex-1 space-y-0.5 overflow-y-auto px-1">
        {collections.isPending &&
          [0, 1, 2].map((i) => <Skeleton key={i} className="mx-2.5 my-2 h-4 bg-fathom-800" />)}
        {collections.data?.map((c) => (
          <NavLink key={c.id} to={`/c/${c.id}`} className={link}>
            <span
              className={clsx(
                'size-1.5 shrink-0 rounded-full',
                c.stats.processing ? 'animate-pulse bg-buoy' : c.stats.ready ? 'bg-kelp' : 'bg-fathom-700',
              )}
              aria-hidden
            />
            <span className="truncate">{c.name}</span>
          </NavLink>
        ))}
        {collections.data?.length === 0 && <p className="px-2.5 text-[13px] text-fathom-300/70">None yet.</p>}
      </nav>

      <div className="mt-3 space-y-0.5 border-t border-fathom-800 pt-3">
        <NavLink to="/integrations" className={link}>
          <Plug className="size-4" /> Integrations
        </NavLink>
        <a href="/docs" target="_blank" rel="noreferrer" className={link({ isActive: false })}>
          <BookOpen className="size-4" /> API reference
        </a>
        <button onClick={onSignOut} className={clsx(link({ isActive: false }), 'w-full')}>
          <LogOut className="size-4" /> Sign out
        </button>
      </div>
      {info && <ServerFooter info={info} />}
    </aside>
  )
}
