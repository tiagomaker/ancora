import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ChevronLeft } from 'lucide-react'
import { Link, NavLink, Outlet, useOutletContext, useParams } from 'react-router-dom'
import { Skeleton } from '../components/ui'
import { api, ApiError, type Collection } from '../lib/api'
import { useCollectionEvents, type LiveState } from '../lib/events'

interface Ctx {
  collection: Collection
  live: LiveState
}

export const useCollection = () => useOutletContext<Ctx>()

export function CollectionLayout() {
  const { collectionId } = useParams()
  const collection = useQuery({
    queryKey: ['collection', collectionId],
    queryFn: () => api<Collection>(`/v1/collections/${collectionId}`),
  })
  const live = useCollectionEvents(collectionId)

  if (collection.error instanceof ApiError && collection.error.status === 404) {
    return (
      <div className="p-10">
        <p className="text-muted">This knowledge base doesn't exist or your key can't see it.</p>
        <Link to="/" className="btn-quiet mt-3 -ml-3">
          <ChevronLeft className="size-4" /> All knowledge bases
        </Link>
      </div>
    )
  }

  const tab = ({ isActive }: { isActive: boolean }) =>
    clsx(
      '-mb-px border-b-2 px-1 pb-2.5 text-sm font-medium transition-colors',
      isActive ? 'border-buoy text-ink' : 'border-transparent text-muted hover:text-ink',
    )

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-line bg-white px-6 pt-6 md:px-10">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            {collection.data ? (
              <>
                <h1 className="truncate text-xl font-semibold tracking-tight">{collection.data.name}</h1>
                <p className="num mt-0.5 text-sm text-muted">
                  {collection.data.stats.ready} of {collection.data.stats.documents} documents ready
                  {collection.data.stats.chunks > 0 && `, ${collection.data.stats.chunks} passages indexed`}
                </p>
              </>
            ) : (
              <>
                <Skeleton className="h-6 w-56" />
                <Skeleton className="mt-2 h-4 w-40" />
              </>
            )}
          </div>
          <LiveBadge state={live} />
        </div>
        <nav className="mt-5 flex gap-6">
          <NavLink to="documents" className={tab}>
            Documents
          </NavLink>
          <NavLink to="chat" className={tab}>
            Ask
          </NavLink>
          <NavLink to="conversations" className={tab}>
            Conversations
          </NavLink>
          <NavLink to="settings" className={tab}>
            Settings
          </NavLink>
        </nav>
      </header>
      <div className="min-h-0 flex-1">
        {collection.data && <Outlet context={{ collection: collection.data, live } satisfies Ctx} />}
      </div>
    </div>
  )
}

function LiveBadge({ state }: { state: LiveState }) {
  const text = { live: 'Live updates on', connecting: 'Connecting…', offline: 'Reconnecting…' }[state]
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 text-xs text-muted" title="Real-time progress from the server">
      <span
        className={clsx(
          'size-1.5 rounded-full',
          state === 'live' ? 'bg-kelp' : state === 'offline' ? 'bg-rust' : 'animate-pulse bg-buoy',
        )}
      />
      {text}
    </span>
  )
}
