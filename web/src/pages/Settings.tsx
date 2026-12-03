import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Field, Spinner, useToast } from '../components/ui'
import { api, type Collection } from '../lib/api'
import { useCollection } from './CollectionLayout'

export function SettingsPage() {
  const { collection } = useCollection()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const toast = useToast()
  const [name, setName] = useState(collection.name)
  const [description, setDescription] = useState(collection.description)
  const [instructions, setInstructions] = useState(collection.instructions)
  const [topK, setTopK] = useState(String(collection.settings.top_k ?? ''))
  const [confirmName, setConfirmName] = useState('')

  const save = useMutation({
    mutationFn: () =>
      api<Collection>(`/v1/collections/${collection.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name,
          description,
          instructions,
          settings: topK ? { top_k: Number(topK) } : {},
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['collection', collection.id] })
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      toast('ok', 'Settings saved')
    },
    onError: (e) => toast('error', e.message),
  })

  const remove = useMutation({
    mutationFn: () => api(`/v1/collections/${collection.id}`, { method: 'DELETE' }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      toast('ok', `Deleted "${collection.name}"`)
      navigate('/')
    },
    onError: (e) => toast('error', e.message),
  })

  return (
    <div className="mx-auto max-w-2xl space-y-10 px-6 py-8 md:px-10">
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <Field label="Name">
          <input className="field" required value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Description">
          <input className="field" value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field
          label="Assistant instructions"
          hint="Sent with every question. Use it for persona, tone, language and business rules. The assistant still only states facts found in your documents."
        >
          <textarea className="field min-h-36" value={instructions} onChange={(e) => setInstructions(e.target.value)} />
        </Field>
        <Field label="Passages per answer" hint="How many of the best-matching passages the assistant reads. More helps broad questions; fewer is faster. Default 8.">
          <input className="field w-28" type="number" min={1} max={50} value={topK} onChange={(e) => setTopK(e.target.value)} placeholder="8" />
        </Field>
        <button className="btn-primary" disabled={save.isPending}>
          {save.isPending && <Spinner />} Save settings
        </button>
      </form>

      <section className="rounded-[var(--radius-panel)] border border-rust/30 p-5">
        <h2 className="font-semibold text-rust">Delete this knowledge base</h2>
        <p className="mt-1 text-sm text-muted">
          Removes its {collection.stats.documents} documents, their passages and {collection.stats.conversations} conversations.
          This can't be undone. Type the name to confirm.
        </p>
        <div className="mt-4 flex gap-2">
          <input className="field max-w-xs" value={confirmName} onChange={(e) => setConfirmName(e.target.value)} placeholder={collection.name} aria-label="Type the name to confirm" />
          <button
            className="btn bg-rust text-white hover:bg-rust/90"
            disabled={confirmName !== collection.name || remove.isPending}
            onClick={() => remove.mutate()}
          >
            {remove.isPending && <Spinner />} Delete knowledge base
          </button>
        </div>
      </section>
    </div>
  )
}
