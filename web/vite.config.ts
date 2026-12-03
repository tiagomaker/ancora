import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the API runs on :8000; the browser talks to it through /api.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.ANCORA_API_URL ?? 'http://localhost:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
      // Interactive API reference served by the backend.
      '/docs': process.env.ANCORA_API_URL ?? 'http://localhost:8000',
      '/redoc': process.env.ANCORA_API_URL ?? 'http://localhost:8000',
      '/openapi.json': process.env.ANCORA_API_URL ?? 'http://localhost:8000',
    },
  },
})
