import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText, Library, MessagesSquare, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { EmptyState, Field, Modal, Skeleton, Spinner, useToast } from '../components/ui'
import { api, formatBytes, timeAgo, type Collection } from '../lib/api'

export function CollectionsPage() {
  const collections = useQuery({ queryKey: ['collections'], queryFn: () => api<Collection[]>('/v1/collections') })
  const [params, setParams] = useSearchParams()
  const creating = params.get('new') === '1'
  const setCreating = (open: boolean) => setParams(open ? { new: '1' } : {})

  return (
    <div className="mx-auto max-w-5xl px-6 py-10 md:px-10">
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Knowledge bases</h1>
          <p className="mt-1 text-muted">Each one holds a set of documents the assistant answers from.</p>
        </div>
        <button className="btn-primary" onClick={() => setCreating(true)}>
          <Plus className="size-4" /> New knowledge base
        </button>
      </header>

      {collections.isPending && (
        <div className="divide-y divide-line rounded-[var(--radius-panel)] border border-line bg-white">
          {[0, 1, 2].map((i) => (
            <div key={i} className="p-5">
              <Skeleton className="h-4 w-48" />
              <Skeleton className="mt-3 h-3 w-80" />
            </div>
          ))}
        </div>
      )}

      {collections.data?.length === 0 && (
        <EmptyState
          icon={<Library className="size-8" />}
          title="Create your first knowledge base"
          action={
            <button className="btn-signal" onClick={() => setCreating(true)}>
              <Plus className="size-4" /> New knowledge base
            </button>
          }
        >
          For example "Product catalog 2026" or "Support policies". You'll upload documents to it next.
        </EmptyState>
      )}

      {!!collections.data?.length && (
        <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-panel)] border border-line bg-white">
          {collections.data.map((c) => (
            <li key={c.id}>
              <Link to={`/c/${c.id}`} className="group flex flex-wrap items-center gap-x-8 gap-y-2 px-5 py-4 hover:bg-chart">
                <div className="min-w-0 flex-1">
                  <p className="font-semibold group-hover:underline">{c.name}</p>
                  <p className="truncate text-sm text-muted">{c.description || 'No description'}</p>
                </div>
                <dl className="num flex gap-6 text-sm text-muted">
                  <div className="flex items-center gap-1.5" title="Documents ready / total">
                    <FileText className="size-4" />
                    <dd>
                      {c.stats.ready}
                      {c.stats.documents !== c.stats.ready && <span className="text-muted/70">/{c.stats.documents}</span>}
                    </dd>
                  </div>
                  <div className="flex items-center gap-1.5" title="Conversations">
                    <MessagesSquare className="size-4" />
                    <dd>{c.stats.conversations}</dd>
                  </div>
                  <dd className="w-16 text-right">{formatBytes(c.stats.size_bytes)}</dd>
                  <dd className="w-24 text-right max-sm:hidden">{timeAgo(c.updated_at)}</dd>
                </dl>
                {c.stats.processing > 0 && (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-buoy-100 px-2 py-0.5 text-xs font-medium text-fathom-900">
                    <Spinner className="size-3" /> Indexing {c.stats.processing}
                  </span>
                )}
              </Link>
            </li>
          ))}
        </ul>
      )}

      {creating && <CreateCollection onClose={() => setCreating(false)} />}
    </div>
  )
}

function CreateCollection({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [instructions, setInstructions] = useState('')
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const toast = useToast()

  const create = useMutation({
    mutationFn: () =>
      api<Collection>('/v1/collections', {
        method: 'POST',
        body: JSON.stringify({ name, description, instructions }),
      }),
    onSuccess: (c) => {
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      toast('ok', `Created "${c.name}"`)
      navigate(`/c/${c.id}/documents`)
    },
    onError: (e) => toast('error', e.message),
  })

  return (
    <Modal title="New knowledge base" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <Field label="Name">
          <input className="field" autoFocus required value={name} onChange={(e) => setName(e.target.value)} placeholder="Product catalog 2026" />
        </Field>
        <Field label="Description" hint="Only shown to your team.">
          <input className="field" value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="How should the assistant behave?" hint="Optional. Tone, persona, language, things to always mention.">
          <textarea
            className="field min-h-24"
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            placeholder="You are the virtual assistant of Trilha Sports. Be friendly and brief, and mention free shipping over R$ 299."
          />
        </Field>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" className="btn-quiet" onClick={onClose}>
            Cancel
          </button>
          <button className="btn-primary" disabled={!name.trim() || create.isPending}>
            {create.isPending && <Spinner />} Create
          </button>
        </div>
      </form>
    </Modal>
  )
}
