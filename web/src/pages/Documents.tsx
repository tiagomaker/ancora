import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { FileText, RotateCcw, Search, Trash2, UploadCloud, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { EmptyState, LoadMore, Modal, Skeleton, SoundingLine, Spinner, StatusText, useToast } from '../components/ui'
import { api, formatBytes, mergePages, nextOffset, randomId, timeAgo, uploadFile, type Doc, type Page } from '../lib/api'
import { useCollection } from './CollectionLayout'

const ACCEPT = '.pdf,.docx,.txt,.md,.markdown,.html,.htm,.csv,.json'
const PARALLEL_UPLOADS = 3

interface Upload {
  id: string
  file: File
  fraction: number
  state: 'waiting' | 'sending' | 'error'
  error?: string
  abort?: () => void
}

export function DocumentsPage() {
  const { collection } = useCollection()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [filter, setFilter] = useState('')
  const [uploads, setUploads] = useState<Upload[]>([])
  const [viewing, setViewing] = useState<Doc | null>(null)

  const documents = useInfiniteQuery({
    queryKey: ['documents', collection.id, filter],
    queryFn: ({ pageParam }) =>
      api<Page<Doc>>(
        `/v1/collections/${collection.id}/documents?limit=200&offset=${pageParam}${filter ? `&q=${encodeURIComponent(filter)}` : ''}`,
      ),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
    // Safety net in case the live connection drops while something is processing.
    refetchInterval: (q) =>
      q.state.data?.pages.some((p) => p.items.some((d) => d.status === 'queued' || d.status === 'processing')) ? 8000 : false,
  })

  // --- Upload queue: a few files at a time, each with byte-level progress ------------------
  // The queue lives in a ref (the source of truth); state is only a render copy.
  const queue = useRef<Upload[]>([])
  const active = useRef(0)
  const sync = () => setUploads([...queue.current])
  const patch = (id: string, change: Partial<Upload>) => {
    queue.current = queue.current.map((u) => (u.id === id ? { ...u, ...change } : u))
    sync()
  }
  const drop = (id: string) => {
    queue.current = queue.current.filter((u) => u.id !== id)
    sync()
  }

  const pump = () => {
    while (active.current < PARALLEL_UPLOADS) {
      const next = queue.current.find((u) => u.state === 'waiting')
      if (!next) return
      active.current++
      const { promise, abort } = uploadFile(collection.id, next.file, (fraction) => patch(next.id, { fraction }))
      patch(next.id, { state: 'sending', abort })
      promise
        .then((result) => {
          drop(next.id)
          if (result.duplicate) toast('ok', `"${next.file.name}" is already in this knowledge base`)
          queryClient.invalidateQueries({ queryKey: ['documents', collection.id] })
          queryClient.invalidateQueries({ queryKey: ['collection', collection.id] })
        })
        .catch((e: Error) => {
          if (queue.current.some((u) => u.id === next.id)) patch(next.id, { state: 'error', error: e.message })
        })
        .finally(() => {
          active.current--
          pump()
        })
    }
  }

  const addFiles = (files: FileList | File[]) => {
    const list = Array.from(files)
    if (!list.length) return
    queue.current = [
      ...queue.current,
      ...list.map((file) => ({ id: randomId(), file, fraction: 0, state: 'waiting' as const })),
    ]
    sync()
    pump()
  }

  const docs = mergePages(documents.data?.pages)
  const total = documents.data?.pages.at(-1)?.total
  const working = docs.filter((d) => d.status === 'queued' || d.status === 'processing').length

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-6 py-8 md:px-10">
      <DropZone onFiles={addFiles} busy={uploads.length > 0 || working > 0} />

      {uploads.length > 0 && (
        <section aria-label="Uploads" className="space-y-2">
          {uploads.map((u) => (
            <div key={u.id} className="flex items-center gap-4 rounded-[var(--radius-control)] border border-line bg-white px-4 py-3">
              <FileText className="size-5 shrink-0 text-fathom-700" />
              <div className="min-w-0 flex-1">
                <div className="flex justify-between gap-3 text-sm">
                  <span className="truncate font-medium">{u.file.name}</span>
                  <span className="num shrink-0 text-muted">
                    {u.state === 'error' ? '' : u.state === 'waiting' ? 'Waiting' : `Uploading ${Math.round(u.fraction * 100)}%`}
                  </span>
                </div>
                {u.state === 'error' ? (
                  <p className="mt-1 text-sm text-rust">{u.error}</p>
                ) : (
                  <div className="mt-2">
                    <SoundingLine progress={u.fraction * 100} status="processing" uploading />
                  </div>
                )}
              </div>
              <button
                className="btn-quiet px-2"
                aria-label={u.state === 'sending' ? 'Cancel upload' : 'Dismiss'}
                onClick={() => {
                  drop(u.id)
                  u.abort?.()
                }}
              >
                <X className="size-4" />
              </button>
            </div>
          ))}
        </section>
      )}

      <section>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">
            Documents{' '}
            {total != null && <span className="num font-normal text-muted">({total})</span>}
          </h2>
          <div className="relative w-64 max-sm:w-full">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" />
            <input className="field pl-9" placeholder="Filter by file name" value={filter} onChange={(e) => setFilter(e.target.value)} />
          </div>
        </div>

        {documents.isPending ? (
          <div className="space-y-2">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-16 w-full" />
            ))}
          </div>
        ) : docs.length === 0 ? (
          filter ? (
            <p className="py-8 text-center text-sm text-muted">No documents match "{filter}".</p>
          ) : (
            <EmptyState icon={<FileText className="size-8" />} title="No documents yet">
              Drop files above. They are processed in the background, so you can keep working while they index.
            </EmptyState>
          )
        ) : (
          <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-panel)] border border-line bg-white">
            {docs.map((d) => (
              <DocumentRow key={d.id} doc={d} onView={() => setViewing(d)} />
            ))}
          </ul>
        )}
        <LoadMore query={documents} />
      </section>

      {viewing && <PassagesModal doc={viewing} onClose={() => setViewing(null)} />}
    </div>
  )
}

function DropZone({ onFiles, busy }: { onFiles: (f: FileList) => void; busy: boolean }) {
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        onFiles(e.dataTransfer.files)
      }}
      className={clsx(
        'flex flex-col items-center rounded-[var(--radius-panel)] border-2 border-dashed px-6 py-9 text-center transition-colors',
        over ? 'border-buoy bg-buoy-100/60' : 'border-line bg-white',
      )}
    >
      <UploadCloud className={clsx('size-8', over ? 'text-fathom-900' : 'text-fathom-700')} />
      <p className="mt-3 font-medium">{over ? 'Release to upload' : 'Drop files here to add them'}</p>
      <p className="mt-1 text-sm text-muted">PDF, Word, text, Markdown, HTML, CSV or JSON. Several at once is fine.</p>
      <button className="btn-primary mt-4" onClick={() => input.current?.click()}>
        Choose files
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPT}
        className="hidden"
        onChange={(e) => {
          if (e.target.files) onFiles(e.target.files)
          e.target.value = ''
        }}
      />
      {busy && <p className="mt-3 text-xs text-muted">You can leave this page; processing continues on the server.</p>}
    </div>
  )
}

function DocumentRow({ doc, onView }: { doc: Doc; onView: () => void }) {
  const { collection } = useCollection()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['documents', collection.id] })
    queryClient.invalidateQueries({ queryKey: ['collection', collection.id] })
    queryClient.invalidateQueries({ queryKey: ['collections'] })
  }
  const remove = useMutation({
    mutationFn: () => api(`/v1/collections/${collection.id}/documents/${doc.id}`, { method: 'DELETE' }),
    onSuccess: () => {
      toast('ok', `Deleted "${doc.filename}"`)
      refresh()
    },
    onError: (e) => toast('error', e.message),
  })
  const reprocess = useMutation({
    mutationFn: () => api(`/v1/collections/${collection.id}/documents/${doc.id}/reprocess`, { method: 'POST' }),
    onSuccess: refresh,
    onError: (e) => toast('error', e.message),
  })

  useEffect(() => {
    if (!confirming) return
    const t = setTimeout(() => setConfirming(false), 4000)
    return () => clearTimeout(t)
  }, [confirming])

  const working = doc.status === 'queued' || doc.status === 'processing'
  return (
    <li className="flex items-center gap-4 px-4 py-3.5">
      <FileText className="size-5 shrink-0 text-fathom-700" />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-3">
          <button
            className="truncate text-left text-sm font-medium hover:underline disabled:no-underline"
            onClick={onView}
            disabled={doc.status !== 'ready'}
          >
            {doc.filename}
          </button>
          <span className="num shrink-0 text-xs text-muted">
            {formatBytes(doc.size_bytes)}
            {doc.page_count ? `, ${doc.page_count} pages` : ''}
            {doc.status === 'ready' ? `, ${doc.chunk_count} passages` : ''}
          </span>
        </div>
        <div className="mt-1.5 flex items-center gap-3">
          <div className="w-40 shrink-0 max-sm:w-24">
            <SoundingLine progress={doc.progress} status={doc.status} />
          </div>
          <span className="num truncate text-xs">
            <StatusText status={doc.status} stage={doc.stage} error={doc.error} />
          </span>
          {working && <span className="num ml-auto text-xs text-muted">{doc.progress}%</span>}
          {!working && <span className="ml-auto text-xs text-muted max-sm:hidden">{timeAgo(doc.created_at)}</span>}
        </div>
      </div>
      <div className="flex shrink-0 items-center">
        {(doc.status === 'failed' || doc.status === 'ready') && (
          <button className="btn-quiet px-2" title="Process again" aria-label="Process again" onClick={() => reprocess.mutate()} disabled={reprocess.isPending}>
            {reprocess.isPending ? <Spinner /> : <RotateCcw className="size-4" />}
          </button>
        )}
        <button
          className={clsx(confirming ? 'btn-danger' : 'btn-quiet', 'px-2')}
          aria-label={confirming ? 'Confirm delete' : 'Delete'}
          onClick={() => (confirming ? remove.mutate() : setConfirming(true))}
          disabled={remove.isPending}
        >
          {remove.isPending ? <Spinner /> : <Trash2 className="size-4" />}
          {confirming && <span>Delete?</span>}
        </button>
      </div>
    </li>
  )
}

interface Chunk {
  id: string
  ordinal: number
  content: string
  page_start: number | null
  page_end: number | null
}

function PassagesModal({ doc, onClose }: { doc: Doc; onClose: () => void }) {
  const chunks = useInfiniteQuery({
    queryKey: ['chunks', doc.id],
    queryFn: ({ pageParam }) =>
      api<Page<Chunk>>(`/v1/collections/${doc.collection_id}/documents/${doc.id}/chunks?limit=200&offset=${pageParam}`),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
  })
  return (
    <Modal title={doc.filename} onClose={onClose}>
      <p className="-mt-1 mb-3 text-sm text-muted">
        The passages the assistant searches. Each one is matched by meaning and by keywords.
      </p>
      <div className="max-h-[55vh] space-y-3 overflow-y-auto pr-1">
        {chunks.isPending && <Skeleton className="h-24" />}
        {mergePages(chunks.data?.pages).map((c) => (
          <article key={c.id} className="rounded-[var(--radius-control)] border border-line p-3">
            <p className="num mb-1 text-xs text-muted">
              Passage {c.ordinal + 1}
              {c.page_start ? `, page ${c.page_start}${c.page_end && c.page_end !== c.page_start ? `–${c.page_end}` : ''}` : ''}
            </p>
            <p className="text-sm whitespace-pre-wrap">{c.content}</p>
          </article>
        ))}
        <LoadMore query={chunks} />
      </div>
    </Modal>
  )
}
