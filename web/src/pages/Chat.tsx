import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowUp, ChevronDown, CircleAlert, Square, SquarePen, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { useNavigate, useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { EmptyState, Skeleton } from '../components/ui'
import { api, PROVIDER_LABELS, randomId, streamPost, type ConversationDetail, type Provider, type ServerInfo, type Source } from '../lib/api'
import { useCollection } from './CollectionLayout'

type Phase = 'searching' | 'writing' | 'done' | 'error'

interface Turn {
  key: string
  role: 'user' | 'assistant'
  content: string
  id?: string
  sources?: Source[]
  phase?: Phase
  error?: string
  latencyMs?: number
  feedback?: number | null
}

export function ChatPage() {
  const { collection } = useCollection()
  const { conversationId } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [turns, setTurns] = useState<Turn[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  // The conversation this page created while streaming; avoids reloading it from the server.
  const ownConversation = useRef<string | null>(null)
  // The conversation whose history is already in `turns`. It's copied once; later refetches are ignored.
  const [loaded, setLoaded] = useState<string | null>(null)

  const history = useQuery({
    queryKey: ['conversation', conversationId],
    queryFn: () => api<ConversationDetail>(`/v1/collections/${collection.id}/conversations/${conversationId}`),
    enabled: !!conversationId && conversationId !== ownConversation.current,
  })

  const loadingHistory = !!conversationId && conversationId !== ownConversation.current && loaded !== conversationId

  useEffect(() => {
    if (conversationId && conversationId === ownConversation.current) return
    setTurns([])
    setLoaded(null)
    ownConversation.current = null
  }, [conversationId])

  useEffect(() => {
    // Wait for any refetch to settle, so an outdated cached copy isn't the one that sticks.
    if (conversationId && loadingHistory && !busy && history.data && !history.isFetching) {
      setLoaded(conversationId)
      setTurns(
        history.data.messages.map((m) => ({
          key: m.id,
          id: m.id,
          role: m.role,
          content: m.content,
          sources: m.sources,
          phase: 'done',
          latencyMs: m.latency_ms ?? undefined,
          feedback: m.feedback,
        })),
      )
    }
  }, [conversationId, loadingHistory, busy, history.data, history.isFetching])

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [turns])

  const updateLast = (change: (t: Turn) => Turn) =>
    setTurns((list) => list.map((t, i) => (i === list.length - 1 ? change(t) : t)))

  const send = async (text: string) => {
    const message = text.trim()
    if (!message || busy || loadingHistory) return
    setInput('')
    setBusy(true)
    setTurns((list) => [
      ...list,
      { key: randomId(), role: 'user', content: message },
      { key: randomId(), role: 'assistant', content: '', phase: 'searching' },
    ])
    const controller = new AbortController()
    abort.current = controller
    try {
      const events = await streamPost(
        `/v1/collections/${collection.id}/chat`,
        { message, conversation_id: conversationId ?? ownConversation.current ?? undefined, channel: 'web' },
        controller.signal,
      )
      for await (const { event, data } of events) {
        if (event === 'conversation' && !conversationId) {
          ownConversation.current = data.conversation_id
          navigate(`/c/${collection.id}/chat/${data.conversation_id}`, { replace: true })
        } else if (event === 'sources') {
          updateLast((t) => ({ ...t, sources: data.sources }))
        } else if (event === 'delta') {
          updateLast((t) => ({ ...t, phase: 'writing', content: t.content + data.text }))
        } else if (event === 'done') {
          updateLast((t) => ({ ...t, phase: 'done', id: data.message_id, latencyMs: data.latency_ms }))
        } else if (event === 'error') {
          updateLast((t) => ({ ...t, phase: 'error', error: data.message }))
        }
      }
    } catch (e) {
      if (controller.signal.aborted) updateLast((t) => ({ ...t, phase: 'done', content: t.content || '_Stopped._' }))
      else updateLast((t) => ({ ...t, phase: 'error', error: (e as Error).message }))
    } finally {
      setBusy(false)
      abort.current = null
      queryClient.invalidateQueries({ queryKey: ['conversation'] })
      queryClient.invalidateQueries({ queryKey: ['conversations', collection.id] })
      queryClient.invalidateQueries({ queryKey: ['collection', collection.id] })
    }
  }

  const info = useQuery({ queryKey: ['server-info'], queryFn: () => api<ServerInfo>('/v1/info') })
  const provider = (collection.settings.llm_provider ?? info.data?.llm.default_provider) as Provider | undefined
  const missingKey = provider && info.data && !info.data.llm.providers[provider]?.configured

  if (history.isLoadingError) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-8" role="alert">
        <EmptyState
          icon={<CircleAlert />}
          title="Couldn't load this conversation"
          action={<button className="btn-quiet" onClick={() => void history.refetch()}>Try again</button>}
        />
      </div>
    )
  }

  const empty = turns.length === 0 && !loadingHistory
  const noDocs = collection.stats.ready === 0

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl px-6 py-8">
          {loadingHistory && turns.length === 0 && (
            <div className="space-y-6">
              <Skeleton className="ml-auto h-10 w-1/2" />
              <Skeleton className="h-24 w-4/5" />
            </div>
          )}
          {empty && <Welcome noDocs={noDocs} name={collection.name} onPick={send} />}
          <div className="space-y-7">
            {turns.map((t) =>
              t.role === 'user' ? (
                <div key={t.key} className="flex justify-end">
                  <p className="max-w-[80%] rounded-[14px] rounded-br-sm bg-fathom-900 px-4 py-2.5 whitespace-pre-wrap text-white">
                    {t.content}
                  </p>
                </div>
              ) : (
                <AssistantTurn key={t.key} turn={t} collectionId={collection.id} conversationId={conversationId} />
              ),
            )}
          </div>
          <div ref={bottom} className="h-4" />
        </div>
      </div>

      <div className="border-t border-line bg-white">
        {missingKey && (
          <p className="mx-auto mt-3 max-w-3xl rounded-[var(--radius-control)] bg-buoy-100 px-3 py-2 text-sm">
            {PROVIDER_LABELS[provider!]} has no API key on the server, so answers can't be written yet. Set{' '}
            <code>{provider === 'openai' ? 'OPENAI_API_KEY' : 'ANTHROPIC_API_KEY'}</code> in the server's <code>.env</code>, or
            pick another provider under Settings.
          </p>
        )}
        <form
          className="mx-auto flex w-full max-w-3xl items-end gap-2 px-6 py-4"
          onSubmit={(e) => {
            e.preventDefault()
            send(input)
          }}
        >
          {turns.length > 0 && (
            <button
              type="button"
              className="btn-quiet mb-0.5 px-2"
              title="New conversation"
              aria-label="New conversation"
              onClick={() => navigate(`/c/${collection.id}/chat`)}
              disabled={busy}
            >
              <SquarePen className="size-4" />
            </button>
          )}
          <textarea
            className="field max-h-40 min-h-[44px] flex-1 resize-none py-2.5"
            rows={1}
            placeholder={noDocs ? 'Add a document first, then ask about it' : 'Ask about your documents'}
            value={input}
            onChange={(e) => {
              setInput(e.target.value)
              e.target.style.height = 'auto'
              e.target.style.height = `${e.target.scrollHeight}px`
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                send(input)
              }
            }}
            aria-label="Your question"
          />
          {busy ? (
            <button type="button" className="btn-primary h-11 w-11 p-0" onClick={() => abort.current?.abort()} aria-label="Stop">
              <Square className="size-3.5 fill-current" />
            </button>
          ) : (
            <button className="btn-signal h-11 w-11 p-0" disabled={!input.trim() || loadingHistory} aria-label="Send">
              <ArrowUp className="size-5" />
            </button>
          )}
        </form>
      </div>
    </div>
  )
}

function Welcome({ noDocs, name, onPick }: { noDocs: boolean; name: string; onPick: (q: string) => void }) {
  const examples = ['What products do you have under R$ 300?', 'What is the return policy?', 'Which items come in size 44?']
  return (
    <div className="pt-[8vh]">
      <h2 className="text-2xl font-semibold tracking-tight">Ask {name}</h2>
      <p className="mt-2 max-w-xl text-muted">
        {noDocs
          ? 'This knowledge base has no ready documents yet. Upload some under Documents and come back.'
          : 'Answers come only from the documents in this knowledge base, written as a conversation. Try one of these, or ask your own.'}
      </p>
      {!noDocs && (
        <div className="mt-6 flex flex-wrap gap-2">
          {examples.map((q) => (
            <button
              key={q}
              onClick={() => onPick(q)}
              className="rounded-full border border-line bg-white px-3.5 py-1.5 text-sm hover:border-fathom-700"
            >
              {q}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function AssistantTurn({ turn, collectionId, conversationId }: { turn: Turn; collectionId: string; conversationId?: string }) {
  const [open, setOpen] = useState(false)
  const [feedback, setFeedback] = useState(turn.feedback ?? 0)
  const rate = useMutation({
    mutationFn: (value: number) =>
      api(`/v1/collections/${collectionId}/conversations/${conversationId}/messages/${turn.id}/feedback`, {
        method: 'POST',
        body: JSON.stringify({ value }),
      }),
  })

  return (
    <div className="max-w-[92%]">
      {turn.phase === 'searching' && (
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <span className="flex gap-1">
            <span className="typing-dot size-1.5 rounded-full bg-fathom-700" />
            <span className="typing-dot size-1.5 rounded-full bg-fathom-700" />
            <span className="typing-dot size-1.5 rounded-full bg-fathom-700" />
          </span>
          {turn.sources ? `Read ${turn.sources.length} passages, writing an answer` : 'Searching your documents'}
        </p>
      )}
      {turn.content && (
        <div className="prose-answer leading-relaxed">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{turn.content}</ReactMarkdown>
          {turn.phase === 'writing' && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-buoy align-middle" />}
        </div>
      )}
      {turn.phase === 'error' && (
        <p className="mt-2 flex items-start gap-2 rounded-[var(--radius-control)] bg-rust-100 px-3 py-2 text-sm text-rust">
          <CircleAlert className="mt-0.5 size-4 shrink-0" /> {turn.error}
        </p>
      )}
      {turn.phase === 'done' && (
        <div className="mt-2 flex items-center gap-1 text-xs text-muted">
          {!!turn.sources?.length && (
            <button className="btn-quiet -ml-2 px-2 py-1 text-xs font-medium" onClick={() => setOpen(!open)} aria-expanded={open}>
              Based on {turn.sources.length} passages
              <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
            </button>
          )}
          {turn.latencyMs != null && <span className="num px-1">{(turn.latencyMs / 1000).toFixed(1)} s</span>}
          {turn.id && conversationId && (
            <span className="ml-1 flex">
              {[1, -1].map((v) => (
                <button
                  key={v}
                  className={clsx('rounded p-1 hover:bg-fathom-100', feedback === v && 'text-fathom-900')}
                  aria-label={v === 1 ? 'Good answer' : 'Bad answer'}
                  aria-pressed={feedback === v}
                  onClick={() => {
                    const next = feedback === v ? 0 : v
                    setFeedback(next)
                    rate.mutate(next)
                  }}
                >
                  {v === 1 ? (
                    <ThumbsUp className={clsx('size-3.5', feedback === 1 && 'fill-current')} />
                  ) : (
                    <ThumbsDown className={clsx('size-3.5', feedback === -1 && 'fill-current')} />
                  )}
                </button>
              ))}
            </span>
          )}
        </div>
      )}
      {open && turn.sources && (
        <ol className="mt-2 space-y-2 border-l-2 border-buoy pl-4">
          {turn.sources.map((s) => (
            <li key={s.chunk_id} className="text-sm">
              <p className="num text-xs font-medium text-muted">
                {s.filename}
                {s.page_start ? `, page ${s.page_start}` : ''}
              </p>
              <p className="line-clamp-3 text-ink/80">{s.snippet}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
