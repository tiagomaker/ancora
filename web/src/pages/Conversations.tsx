import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { MessagesSquare, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { EmptyState, LoadMore, Skeleton } from '../components/ui'
import { api, mergePages, nextOffset, timeAgo, type Conversation, type ConversationDetail, type Page } from '../lib/api'
import { useCollection } from './CollectionLayout'

const CHANNELS = ['all', 'web', 'api', 'whatsapp']

export function ConversationsPage() {
  const { collection } = useCollection()
  const [channel, setChannel] = useState('all')
  const [selected, setSelected] = useState<string | null>(null)

  const list = useInfiniteQuery({
    queryKey: ['conversations', collection.id, channel],
    queryFn: ({ pageParam }) =>
      api<Page<Conversation>>(
        `/v1/collections/${collection.id}/conversations?limit=100&offset=${pageParam}${channel !== 'all' ? `&channel=${channel}` : ''}`,
      ),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
    refetchInterval: 15_000,
  })
  const conversations = mergePages(list.data?.pages)

  return (
    <div className="grid h-full md:grid-cols-[minmax(260px,340px)_1fr]">
      <aside className="flex min-h-0 flex-col border-r border-line bg-white">
        <div className="flex gap-1 border-b border-line p-3" role="tablist" aria-label="Channel">
          {CHANNELS.map((c) => (
            <button
              key={c}
              role="tab"
              aria-selected={channel === c}
              onClick={() => setChannel(c)}
              className={clsx(
                'rounded-full px-3 py-1 text-xs font-medium capitalize',
                channel === c ? 'bg-fathom-900 text-white' : 'text-muted hover:bg-fathom-100',
              )}
            >
              {c === 'whatsapp' ? 'WhatsApp' : c === 'api' ? 'API' : c}
            </button>
          ))}
        </div>
        <ul className="flex-1 divide-y divide-line overflow-y-auto">
          {list.isPending &&
            [0, 1, 2, 3].map((i) => (
              <li key={i} className="p-4">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="mt-2 h-3 w-1/3" />
              </li>
            ))}
          {conversations.map((c) => (
            <li key={c.id}>
              <button
                onClick={() => setSelected(c.id)}
                className={clsx('w-full px-4 py-3 text-left hover:bg-chart', selected === c.id && 'bg-fathom-100/60')}
              >
                <p className="truncate text-sm font-medium">{c.title}</p>
                <p className="mt-0.5 flex gap-2 text-xs text-muted">
                  <span className="capitalize">{c.channel}</span>
                  {c.external_id && <span className="num truncate">{c.external_id}</span>}
                  <span className="ml-auto shrink-0">{timeAgo(c.updated_at)}</span>
                </p>
              </button>
            </li>
          ))}
          {list.data && conversations.length === 0 && (
            <li className="p-6 text-center text-sm text-muted">No conversations here yet.</li>
          )}
          {list.hasNextPage && (
            <li>
              <LoadMore query={list} />
            </li>
          )}
        </ul>
      </aside>
      <section className="min-h-0 overflow-y-auto max-md:hidden">
        {selected ? (
          <Transcript collectionId={collection.id} conversationId={selected} />
        ) : (
          <div className="p-10">
            <EmptyState icon={<MessagesSquare className="size-8" />} title="Pick a conversation">
              Every question asked here, through the API or from a WhatsApp bot, is kept so you can review answers and spot gaps
              in your documents.
            </EmptyState>
          </div>
        )}
      </section>
    </div>
  )
}

function Transcript({ collectionId, conversationId }: { collectionId: string; conversationId: string }) {
  const conv = useQuery({
    queryKey: ['conversation', conversationId],
    queryFn: () => api<ConversationDetail>(`/v1/collections/${collectionId}/conversations/${conversationId}`),
  })
  if (conv.isPending)
    return (
      <div className="space-y-4 p-8">
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="h-20 w-3/4" />
      </div>
    )
  if (!conv.data) return null
  const c = conv.data
  return (
    <div className="mx-auto max-w-3xl px-8 py-8">
      <div className="mb-6 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{c.title}</h2>
        {c.channel === 'web' && (
          <Link to={`/c/${collectionId}/chat/${c.id}`} className="btn-quiet text-sm">
            Continue in Ask
          </Link>
        )}
      </div>
      <div className="space-y-5">
        {c.messages.map((m) => (
          <div key={m.id} className={m.role === 'user' ? 'flex justify-end' : ''}>
            {m.role === 'user' ? (
              <p className="max-w-[80%] rounded-[14px] rounded-br-sm bg-fathom-900 px-4 py-2.5 whitespace-pre-wrap text-white">
                {m.content}
              </p>
            ) : (
              <div>
                <div className="prose-answer">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                </div>
                <p className="num mt-1.5 flex items-center gap-2 text-xs text-muted">
                  {m.sources.length} passages
                  {m.latency_ms != null && `, ${(m.latency_ms / 1000).toFixed(1)} s`}
                  {m.feedback === 1 && <ThumbsUp className="size-3.5 fill-current text-kelp" />}
                  {m.feedback === -1 && <ThumbsDown className="size-3.5 fill-current text-rust" />}
                </p>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
