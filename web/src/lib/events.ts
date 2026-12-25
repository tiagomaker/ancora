// Live document progress: one SSE connection per collection, merged into the query cache
// so every list and counter updates without polling.

import { useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { streamGet, type Doc, type Page } from './api'

export type LiveState = 'connecting' | 'live' | 'offline'

export function useCollectionEvents(collectionId: string | undefined): LiveState {
  const queryClient = useQueryClient()
  const [state, setState] = useState<LiveState>('connecting')

  useEffect(() => {
    if (!collectionId) return
    const controller = new AbortController()
    let retry = 0
    let stopped = false

    const run = async () => {
      while (!stopped) {
        try {
          setState('connecting')
          const events = await streamGet(`/v1/events?collection_id=${collectionId}`, controller.signal)
          setState('live')
          retry = 0
          for await (const { event, data } of events) {
            if (event === 'ping') continue
            if (event === 'document.progress') {
              queryClient.setQueriesData<InfiniteData<Page<Doc>>>({ queryKey: ['documents', collectionId] }, (old) =>
                old
                  ? {
                      ...old,
                      pages: old.pages.map((p) => ({
                        ...p,
                        items: p.items.map((d) =>
                          d.id === data.document_id
                            ? { ...d, status: data.status, stage: data.stage, progress: data.progress, error: data.error ?? d.error }
                            : d,
                        ),
                      })),
                    }
                  : old,
              )
              if (data.status === 'ready' || data.status === 'failed') {
                queryClient.invalidateQueries({ queryKey: ['documents', collectionId] })
                queryClient.invalidateQueries({ queryKey: ['collection', collectionId] })
                queryClient.invalidateQueries({ queryKey: ['collections'] })
              }
            } else if (event === 'document.created' || event === 'document.deleted') {
              queryClient.invalidateQueries({ queryKey: ['documents', collectionId] })
              queryClient.invalidateQueries({ queryKey: ['collection', collectionId] })
            }
          }
        } catch {
          if (controller.signal.aborted) return
        }
        if (stopped) return
        setState('offline')
        retry = Math.min(retry + 1, 5)
        await new Promise((r) => setTimeout(r, 1000 * 2 ** retry))
        // Catch up on anything missed while disconnected.
        queryClient.invalidateQueries({ queryKey: ['documents', collectionId] })
      }
    }
    run()
    return () => {
      stopped = true
      controller.abort()
    }
  }, [collectionId, queryClient])

  return state
}
