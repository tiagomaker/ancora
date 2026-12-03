import { KeyRound } from 'lucide-react'
import { useState } from 'react'
import { Logo } from '../components/Sidebar'

export function SignIn({ onSignIn, error }: { onSignIn: (key: string) => void; error?: string }) {
  const [value, setValue] = useState('')
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_1.1fr]">
      <section className="relative hidden overflow-hidden bg-fathom-900 p-12 text-white lg:flex lg:flex-col">
        <Logo />
        <div className="mt-auto max-w-md">
          <p className="text-[2.6rem] leading-[1.1] font-semibold tracking-tight">
            Answers that stay anchored to what you wrote.
          </p>
          <p className="mt-5 text-fathom-300">
            Upload a catalog, a price list or a manual. Customers and staff ask in plain language; Ancora replies
            using only those documents.
          </p>
        </div>
        <Soundings />
      </section>

      <section className="flex items-center justify-center p-6">
        <form
          className="w-full max-w-sm"
          onSubmit={(e) => {
            e.preventDefault()
            if (value.trim()) onSignIn(value.trim())
          }}
        >
          <div className="mb-8 lg:hidden">
            <Logo dark />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight">Sign in with an API key</h1>
          <p className="mt-2 text-sm text-muted">
            Use the admin key from your server's <code>ANCORA_ADMIN_API_KEY</code>, or a key created under
            Integrations.
          </p>
          <label className="mt-6 block">
            <span className="label">API key</span>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" />
              <input
                className="field pl-9"
                type="password"
                autoComplete="current-password"
                autoFocus
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder="anc_…"
              />
            </div>
          </label>
          {error && <p className="mt-2 text-sm text-rust">{error}</p>}
          <button className="btn-primary mt-5 w-full py-2.5" disabled={!value.trim()}>
            Sign in
          </button>
          <p className="mt-4 text-[13px] text-muted">The key is kept in this browser only.</p>
        </form>
      </section>
    </div>
  )
}

/** Depth soundings, as printed on nautical charts: decorative, one quiet texture. */
function Soundings() {
  const marks = [
    [12, 18, '7'], [28, 9, '12'], [46, 22, '18'], [64, 12, '23'], [80, 26, '31'],
    [18, 40, '9'], [38, 34, '15'], [58, 44, '26'], [76, 38, '34'], [88, 50, '41'],
  ] as const
  return (
    <svg className="pointer-events-none absolute inset-x-0 top-24 h-72 w-full text-fathom-700" viewBox="0 0 100 60" aria-hidden>
      <path d="M0 30 C 20 22, 35 40, 55 30 S 85 18, 100 28" fill="none" stroke="currentColor" strokeWidth="0.25" strokeDasharray="1 1" />
      <path d="M0 44 C 25 36, 40 54, 60 44 S 88 34, 100 42" fill="none" stroke="currentColor" strokeWidth="0.25" strokeDasharray="1 1" />
      {marks.map(([x, y, d]) => (
        <text key={`${x}-${y}`} x={x} y={y} fontSize="3" fill="currentColor" fontStyle="italic">
          {d}
        </text>
      ))}
    </svg>
  )
}
