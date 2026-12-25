// Typed client for the Ancora API.

export const API_BASE = import.meta.env.VITE_API_BASE ?? '/api'
const KEY_STORAGE = 'ancora.apiKey'

export function getApiKey(): string | null {
  return localStorage.getItem(KEY_STORAGE)
}
export function setApiKey(key: string | null) {
  if (key) localStorage.setItem(KEY_STORAGE, key)
  else localStorage.removeItem(KEY_STORAGE)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function authHeaders(): Record<string, string> {
  const key = getApiKey()
  return key ? { Authorization: `Bearer ${key}` } : {}
}

/** The API's `detail`: a string, or a list of validation errors (422). */
function detailMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((d: { msg: string }) => d.msg).join('; ')
  return fallback
}

async function errorFrom(res: Response): Promise<ApiError> {
  const body: unknown = await res.json().catch(() => null) // not JSON
  return new ApiError(res.status, detailMessage(body, `Request failed (${res.status})`))
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...authHeaders(), ...(init.headers as Record<string, string>) }
  if (init.body && !(init.body instanceof FormData)) headers['Content-Type'] = 'application/json'
  const res = await fetch(API_BASE + path, { ...init, headers })
  if (!res.ok) throw await errorFrom(res)
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

// --- Types -------------------------------------------------------------------------------

export type DocumentStatus = 'queued' | 'processing' | 'ready' | 'failed'

export interface CollectionStats {
  documents: number
  ready: number
  processing: number
  failed: number
  chunks: number
  size_bytes: number
  conversations: number
}

export interface Collection {
  id: string
  name: string
  description: string
  instructions: string
  settings: { top_k?: number; min_relevance?: number; llm_provider?: Provider; llm_model?: string }
  created_at: string
  updated_at: string
  stats: CollectionStats
}

export interface Doc {
  id: string
  collection_id: string
  filename: string
  content_type: string
  size_bytes: number
  status: DocumentStatus
  stage: string
  progress: number
  error: string | null
  page_count: number | null
  chunk_count: number
  char_count: number
  created_at: string
  processed_at: string | null
}

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

/** `getNextPageParam` for infinite queries over a `Page`. */
export function nextOffset(page: Page<unknown>): number | undefined {
  const next = page.offset + page.items.length
  return page.items.length > 0 && next < page.total ? next : undefined
}

/** All loaded items. Rows can shift between pages while loading, so repeats are dropped. */
export function mergePages<T extends { id: string }>(pages: Page<T>[] = []): T[] {
  return [...new Map(pages.flatMap((p) => p.items).map((item) => [item.id, item] as const)).values()]
}

export interface Source {
  chunk_id: string
  document_id: string
  filename: string
  snippet: string
  page_start: number | null
  page_end: number | null
  score: number
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources: Source[]
  usage: Record<string, unknown>
  latency_ms: number | null
  feedback: number | null
  created_at: string
}

export interface Conversation {
  id: string
  collection_id: string
  external_id: string | null
  channel: string
  title: string
  created_at: string
  updated_at: string
}

export interface ConversationDetail extends Conversation {
  messages: Message[]
}

export interface ApiKey {
  id: string
  name: string
  prefix: string
  scopes: string[]
  collection_ids: string[] | null
  created_at: string
  last_used_at: string | null
  revoked_at: string | null
}

export interface Webhook {
  id: string
  url: string
  events: string[]
  active: boolean
  description: string
  created_at: string
}

export type Provider = 'anthropic' | 'openai' | 'extractive'

export interface ProviderStatus {
  configured: boolean
  default_model: string
  base_url?: string
}

export const PROVIDER_LABELS: Record<Provider, string> = {
  anthropic: 'Anthropic (Claude)',
  openai: 'OpenAI',
  extractive: 'Offline (shows passages, no AI)',
}

export interface ServerInfo {
  version: string
  llm: { default_provider: Provider; providers: Record<Provider, ProviderStatus> }
  embeddings: { provider: string; model: string; dim: number }
  reranker: string | null
  limits: { max_upload_mb: number; rate_limit_per_minute: number }
  supported_extensions: string[]
  queue: { queued?: number }
}

// --- Server-Sent Events over fetch (lets us send the Authorization header) ---------------

export interface SseEvent {
  event: string
  data: any // eslint-disable-line @typescript-eslint/no-explicit-any
}

export async function* readSse(res: Response): AsyncGenerator<SseEvent> {
  if (!res.body) return
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    let index
    while ((index = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, index)
      buffer = buffer.slice(index + 2)
      let event = 'message'
      const data: string[] = []
      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
      }
      if (!data.length) continue
      try {
        yield { event, data: JSON.parse(data.join('\n')) }
      } catch {
        /* ignore malformed frames */
      }
    }
  }
}

export async function streamPost(path: string, body: unknown, signal?: AbortSignal) {
  const res = await fetch(API_BASE + path, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) throw await errorFrom(res)
  return readSse(res)
}

export async function streamGet(path: string, signal?: AbortSignal) {
  const res = await fetch(API_BASE + path, {
    headers: { ...authHeaders(), Accept: 'text/event-stream' },
    signal,
  })
  if (!res.ok) throw await errorFrom(res)
  return readSse(res)
}

// --- Upload with real byte progress (fetch can't report upload progress yet) -------------

export interface UploadResult {
  document: Doc
  duplicate: boolean
}

export function uploadFile(
  collectionId: string,
  file: File,
  onProgress: (fraction: number) => void,
): { promise: Promise<UploadResult>; abort: () => void } {
  const xhr = new XMLHttpRequest()
  const promise = new Promise<UploadResult>((resolve, reject) => {
    xhr.open('POST', `${API_BASE}/v1/collections/${collectionId}/documents`)
    const key = getApiKey()
    if (key) xhr.setRequestHeader('Authorization', `Bearer ${key}`)
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    xhr.onload = () => {
      let body: any // eslint-disable-line @typescript-eslint/no-explicit-any
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        body = {}
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body[0])
      else reject(new ApiError(xhr.status, detailMessage(body, `Upload failed (${xhr.status})`)))
    }
    xhr.onerror = () => reject(new ApiError(0, 'Network error during upload'))
    xhr.onabort = () => reject(new ApiError(0, 'Upload cancelled'))
    const form = new FormData()
    form.append('files', file)
    xhr.send(form)
  })
  return { promise, abort: () => xhr.abort() }
}

// --- Browser helpers that also work over plain http, where some APIs are missing ----------

export function randomId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
}

/** Copies text and reports whether it worked. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    /* unavailable or denied: use the older way below */
  }
  const focused = document.activeElement
  const area = document.createElement('textarea')
  area.value = text
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  try {
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    area.remove()
    if (focused instanceof HTMLElement) focused.focus()
  }
}

// --- Formatting helpers ------------------------------------------------------------------

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`
}

export function timeAgo(iso: string): string {
  const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000)
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
  if (seconds < 60) return rtf.format(-seconds, 'second')
  if (seconds < 3600) return rtf.format(-Math.round(seconds / 60), 'minute')
  if (seconds < 86400) return rtf.format(-Math.round(seconds / 3600), 'hour')
  return rtf.format(-Math.round(seconds / 86400), 'day')
}
