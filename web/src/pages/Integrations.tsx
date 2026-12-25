import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, KeyRound, Plus, Trash2, Webhook as WebhookIcon } from 'lucide-react'
import { useState } from 'react'
import { EmptyState, Field, Modal, Skeleton, Spinner, useToast } from '../components/ui'
import { api, ApiError, copyText, timeAgo, type ApiKey, type Collection, type Webhook } from '../lib/api'

export function IntegrationsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-12 px-6 py-10 md:px-10">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Integrations</h1>
        <p className="mt-1 max-w-2xl text-muted">
          Connect a WhatsApp bot, a helpdesk or your own app. Give each one its own key, limited to what it needs.
        </p>
      </header>
      <QuickStart />
      <ApiKeys />
      <Webhooks />
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false)
  return (
    <button
      className="btn-quiet px-2 py-1 text-xs"
      onClick={async () => {
        if (!(await copyText(text))) return
        setDone(true)
        setTimeout(() => setDone(false), 1500)
      }}
    >
      {done ? <Check className="size-3.5" /> : <Copy className="size-3.5" />} {done ? 'Copied' : 'Copy'}
    </button>
  )
}

function QuickStart() {
  const collections = useQuery({ queryKey: ['collections'], queryFn: () => api<Collection[]>('/v1/collections') })
  const id = collections.data?.[0]?.id ?? '<collection-id>'
  const origin = window.location.origin
  const snippet = `curl -X POST ${origin}/api/v1/collections/${id}/chat \\
  -H "Authorization: Bearer <your-api-key>" \\
  -H "Content-Type: application/json" \\
  -d '{
    "message": "Do you have running shoes in size 42?",
    "external_id": "+5511999990000",
    "channel": "whatsapp",
    "stream": false
  }'`
  return (
    <section>
      <h2 className="text-lg font-semibold">Answer a customer from your bot</h2>
      <p className="mt-1 max-w-2xl text-sm text-muted">
        Send each incoming message with the customer's number as <code>external_id</code>. Ancora keeps the conversation history
        for that number and returns the reply in <code>answer</code>, ready to send back.
      </p>
      <div className="mt-4 overflow-hidden rounded-[var(--radius-panel)] bg-fathom-950">
        <div className="flex items-center justify-between border-b border-fathom-800 px-4 py-1.5">
          <span className="text-xs text-fathom-300">Request</span>
          <CopyButton text={snippet} />
        </div>
        <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-fathom-100">{snippet}</pre>
      </div>
      <p className="mt-2 text-sm text-muted">
        Set <code>"stream": true</code> to receive the answer as it's written (Server-Sent Events). Full details in the{' '}
        <a className="underline" href="/docs" target="_blank" rel="noreferrer">
          API reference
        </a>
        .
      </p>
    </section>
  )
}

const SCOPE_LABELS: Record<string, string> = {
  chat: 'Ask questions',
  read: 'Read knowledge bases and conversations',
  'documents:write': 'Upload and delete documents',
  'collections:write': 'Create and edit knowledge bases',
  admin: 'Full access, including keys',
}

function ApiKeys() {
  const queryClient = useQueryClient()
  const toast = useToast()
  const [creating, setCreating] = useState(false)
  const keys = useQuery({ queryKey: ['api-keys'], queryFn: () => api<ApiKey[]>('/v1/api-keys'), retry: false })
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/v1/api-keys/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['api-keys'] })
      toast('ok', 'Key revoked')
    },
  })

  if (keys.error instanceof ApiError && keys.error.status === 403)
    return <p className="text-sm text-muted">Sign in with an admin key to manage API keys and webhooks.</p>

  const live = keys.data?.filter((k) => !k.revoked_at) ?? []
  return (
    <section>
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold">API keys</h2>
          <p className="mt-1 text-sm text-muted">Keys are shown once when created. Revoke any key you no longer use.</p>
        </div>
        <button className="btn-primary" onClick={() => setCreating(true)}>
          <Plus className="size-4" /> Create key
        </button>
      </div>
      <div className="mt-4">
        {keys.isPending ? (
          <Skeleton className="h-20" />
        ) : live.length === 0 ? (
          <EmptyState icon={<KeyRound className="size-7" />} title="No keys yet">
            Create one per integration, for example "WhatsApp bot" with permission to ask questions only.
          </EmptyState>
        ) : (
          <ul className="divide-y divide-line rounded-[var(--radius-panel)] border border-line bg-white">
            {live.map((k) => (
              <li key={k.id} className="flex flex-wrap items-center gap-4 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{k.name}</p>
                  <p className="text-xs text-muted">
                    <code>{k.prefix}…</code> {k.scopes.map((s) => SCOPE_LABELS[s] ?? s).join(', ')}
                    {k.collection_ids && `, ${k.collection_ids.length} knowledge base${k.collection_ids.length > 1 ? 's' : ''}`}
                  </p>
                </div>
                <span className="text-xs text-muted">{k.last_used_at ? `Used ${timeAgo(k.last_used_at)}` : 'Never used'}</span>
                <button className="btn-danger px-2 py-1 text-xs" onClick={() => revoke.mutate(k.id)}>
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {creating && <CreateKey onClose={() => setCreating(false)} />}
    </section>
  )
}

function CreateKey({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const toast = useToast()
  const collections = useQuery({ queryKey: ['collections'], queryFn: () => api<Collection[]>('/v1/collections') })
  const [name, setName] = useState('')
  const [scopes, setScopes] = useState<string[]>(['chat', 'read'])
  const [only, setOnly] = useState<string[]>([])
  const [created, setCreated] = useState<string | null>(null)

  const create = useMutation({
    mutationFn: () =>
      api<ApiKey & { key: string }>('/v1/api-keys', {
        method: 'POST',
        body: JSON.stringify({ name, scopes, collection_ids: only.length ? only : null }),
      }),
    onSuccess: (k) => {
      setCreated(k.key)
      queryClient.invalidateQueries({ queryKey: ['api-keys'] })
    },
    onError: (e) => toast('error', e.message),
  })

  const toggle = (list: string[], value: string) => (list.includes(value) ? list.filter((v) => v !== value) : [...list, value])

  if (created)
    return (
      <Modal title="Copy your new key" onClose={onClose}>
        <p className="text-sm text-muted">This is the only time it's shown. Store it in your bot's configuration now.</p>
        <div className="mt-4 flex items-center gap-2 rounded-[var(--radius-control)] bg-buoy-100 p-3">
          <code className="flex-1 text-sm break-all">{created}</code>
          <CopyButton text={created} />
        </div>
        <div className="mt-5 flex justify-end">
          <button className="btn-primary" onClick={onClose}>
            Done
          </button>
        </div>
      </Modal>
    )

  return (
    <Modal title="Create API key" onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <Field label="Name" hint="Who or what uses it.">
          <input className="field" autoFocus required value={name} onChange={(e) => setName(e.target.value)} placeholder="WhatsApp bot" />
        </Field>
        <fieldset>
          <legend className="label">Permissions</legend>
          <div className="space-y-1.5">
            {Object.entries(SCOPE_LABELS).map(([scope, label]) => (
              <label key={scope} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="accent-fathom-900" checked={scopes.includes(scope)} onChange={() => setScopes(toggle(scopes, scope))} />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        {!!collections.data?.length && (
          <fieldset>
            <legend className="label">Knowledge bases</legend>
            <p className="hint mb-2">Leave all unchecked to allow every knowledge base.</p>
            <div className="max-h-36 space-y-1.5 overflow-y-auto">
              {collections.data.map((c) => (
                <label key={c.id} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="accent-fathom-900" checked={only.includes(c.id)} onChange={() => setOnly(toggle(only, c.id))} />
                  {c.name}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-quiet" onClick={onClose}>
            Cancel
          </button>
          <button className="btn-primary" disabled={!name.trim() || !scopes.length || create.isPending}>
            {create.isPending && <Spinner />} Create key
          </button>
        </div>
      </form>
    </Modal>
  )
}

function Webhooks() {
  const queryClient = useQueryClient()
  const toast = useToast()
  const hooks = useQuery({ queryKey: ['webhooks'], queryFn: () => api<Webhook[]>('/v1/webhooks'), retry: false })
  const events = useQuery({ queryKey: ['webhook-events'], queryFn: () => api<Record<string, string>>('/v1/webhooks/events'), retry: false })
  const [url, setUrl] = useState('')
  const [chosen, setChosen] = useState<string[]>(['document.ready'])
  const [secret, setSecret] = useState<string | null>(null)

  const create = useMutation({
    mutationFn: () => api<Webhook & { secret: string }>('/v1/webhooks', { method: 'POST', body: JSON.stringify({ url, events: chosen }) }),
    onSuccess: (w) => {
      setSecret(w.secret)
      setUrl('')
      queryClient.invalidateQueries({ queryKey: ['webhooks'] })
    },
    onError: (e) => toast('error', e.message),
  })
  const remove = useMutation({
    mutationFn: (id: string) => api(`/v1/webhooks/${id}`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['webhooks'] }),
  })

  if (hooks.error) return null
  return (
    <section>
      <h2 className="text-lg font-semibold">Notifications to your systems</h2>
      <p className="mt-1 max-w-2xl text-sm text-muted">
        Ancora calls your URL when something happens, for example when a document finishes indexing. Each call is signed with a
        secret (<code>X-Ancora-Signature</code>) and retried if your server is down.
      </p>
      <form
        className="mt-4 rounded-[var(--radius-panel)] border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <div className="flex flex-wrap gap-2">
          <input className="field min-w-64 flex-1" type="url" required placeholder="https://example.com/hooks/ancora" value={url} onChange={(e) => setUrl(e.target.value)} aria-label="Webhook URL" />
          <button className="btn-primary" disabled={!url || !chosen.length || create.isPending}>
            {create.isPending ? <Spinner /> : <WebhookIcon className="size-4" />} Add webhook
          </button>
        </div>
        <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5">
          {Object.entries(events.data ?? {}).map(([event, description]) => (
            <label key={event} className="flex items-center gap-2 text-sm" title={description}>
              <input
                type="checkbox"
                className="accent-fathom-900"
                checked={chosen.includes(event)}
                onChange={() => setChosen(chosen.includes(event) ? chosen.filter((e) => e !== event) : [...chosen, event])}
              />
              <code className="text-[13px]">{event}</code>
            </label>
          ))}
        </div>
      </form>
      {secret && (
        <div className="mt-3 flex items-center gap-2 rounded-[var(--radius-control)] bg-buoy-100 p-3 text-sm">
          <span className="text-muted">Signing secret, shown once:</span>
          <code className="flex-1 break-all">{secret}</code>
          <CopyButton text={secret} />
        </div>
      )}
      {!!hooks.data?.length && (
        <ul className="mt-4 divide-y divide-line rounded-[var(--radius-panel)] border border-line bg-white">
          {hooks.data.map((h) => (
            <li key={h.id} className="flex items-center gap-4 px-4 py-3 text-sm">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{h.url}</p>
                <p className="text-xs text-muted">{h.events.join(', ')}</p>
              </div>
              <button className="btn-danger px-2" aria-label="Delete webhook" onClick={() => remove.mutate(h.id)}>
                <Trash2 className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
