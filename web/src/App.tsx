import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Sidebar } from './components/Sidebar'
import { Spinner } from './components/ui'
import { api, ApiError, getApiKey, setApiKey, type ServerInfo } from './lib/api'
import { ChatPage } from './pages/Chat'
import { CollectionLayout } from './pages/CollectionLayout'
import { CollectionsPage } from './pages/Collections'
import { ConversationsPage } from './pages/Conversations'
import { DocumentsPage } from './pages/Documents'
import { IntegrationsPage } from './pages/Integrations'
import { SettingsPage } from './pages/Settings'
import { SignIn } from './pages/SignIn'

export default function App() {
  const [key, setKey] = useState(getApiKey())
  const queryClient = useQueryClient()

  const info = useQuery({
    queryKey: ['info', key],
    queryFn: () => api<ServerInfo>('/v1/info'),
    enabled: !!key,
    retry: false,
  })

  const signOut = () => {
    setApiKey(null)
    queryClient.clear()
    setKey(null)
  }

  if (!key || (info.error instanceof ApiError && info.error.status === 401)) {
    return (
      <SignIn
        error={key ? 'That key was not accepted.' : undefined}
        onSignIn={(k) => {
          setApiKey(k)
          setKey(k)
        }}
      />
    )
  }

  if (info.isPending) {
    return (
      <div className="flex h-screen items-center justify-center gap-3 text-muted">
        <Spinner /> Connecting to Ancora
      </div>
    )
  }

  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar info={info.data} onSignOut={signOut} />
      <main className="min-w-0 flex-1 overflow-y-auto">
        {info.error && (
          <div className="bg-rust-100 px-6 py-2 text-sm text-rust">
            Can't reach the API: {info.error.message}. Check that it is running.
          </div>
        )}
        <Routes>
          <Route path="/" element={<CollectionsPage />} />
          <Route path="/integrations" element={<IntegrationsPage />} />
          <Route path="/c/:collectionId" element={<CollectionLayout />}>
            <Route index element={<Navigate to="documents" replace />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="chat" element={<ChatPage />} />
            <Route path="chat/:conversationId" element={<ChatPage />} />
            <Route path="conversations" element={<ConversationsPage />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  )
}
