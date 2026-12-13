import { FormEvent, useEffect, useState } from 'react'

type Tokens = {
  access_token: string
  refresh_token: string
  token_type: string
}

type Investigation = {
  id: number
  title: string
  description: string | null
}

const API_URL = ''

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  accessToken?: string,
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      ...options.headers,
    },
  })

  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || `Request failed with status ${response.status}`)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export default function App() {
  const [tokens, setTokens] = useState<Tokens | null>(() => {
    const stored = localStorage.getItem('metaanalyzer_tokens')
    return stored ? JSON.parse(stored) : null
  })
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [investigations, setInvestigations] = useState<Investigation[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (tokens) localStorage.setItem('metaanalyzer_tokens', JSON.stringify(tokens))
    else localStorage.removeItem('metaanalyzer_tokens')
  }, [tokens])

  useEffect(() => {
    if (!tokens) return
    apiRequest<Investigation[]>('/api/investigations', {}, tokens.access_token)
      .then(setInvestigations)
      .catch((reason: Error) => setError(reason.message))
  }, [tokens])

  async function submitAuth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    const form = new FormData(event.currentTarget)
    const payload = {
      email: String(form.get('email')),
      password: String(form.get('password')),
      ...(mode === 'register' ? { full_name: String(form.get('fullName') || '') } : {}),
    }

    try {
      if (mode === 'register') {
        await apiRequest('/api/auth/register', {
          method: 'POST',
          body: JSON.stringify(payload),
        })
      }
      const nextTokens = await apiRequest<Tokens>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: payload.email, password: payload.password }),
      })
      setTokens(nextTokens)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Authentication failed')
    } finally {
      setBusy(false)
    }
  }

  async function createInvestigation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!tokens) return
    setBusy(true)
    setError('')
    const form = new FormData(event.currentTarget)
    try {
      const created = await apiRequest<Investigation>(
        '/api/investigations',
        {
          method: 'POST',
          body: JSON.stringify({
            title: String(form.get('title')),
            description: String(form.get('description') || ''),
          }),
        },
        tokens.access_token,
      )
      setInvestigations((current) => [created, ...current])
      event.currentTarget.reset()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create investigation')
    } finally {
      setBusy(false)
    }
  }

  function logout() {
    setTokens(null)
    setInvestigations([])
  }

  if (!tokens) {
    return (
      <main className="auth-page">
        <section className="brand-panel">
          <div className="brand-mark">M</div>
          <p className="eyebrow">Digital forensics workspace</p>
          <h1>MetaAnalyzer</h1>
          <p>Metadata extraction, investigation, and evidence analysis in one focused workspace.</p>
        </section>
        <section className="auth-card">
          <div className="auth-tabs">
            <button className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')} type="button">Sign in</button>
            <button className={mode === 'register' ? 'active' : ''} onClick={() => setMode('register')} type="button">Create account</button>
          </div>
          <form onSubmit={submitAuth}>
            {mode === 'register' && (
              <label>
                Full name
                <input name="fullName" type="text" maxLength={200} placeholder="Alex Morgan" />
              </label>
            )}
            <label>
              Email
              <input name="email" type="email" required placeholder="investigator@example.com" />
            </label>
            <label>
              Password
              <input name="password" type="password" required minLength={12} placeholder="At least 12 characters" />
            </label>
            {error && <p className="error" role="alert">{error}</p>}
            <button className="primary" disabled={busy} type="submit">
              {busy ? 'Please wait...' : mode === 'login' ? 'Sign in' : 'Create account'}
            </button>
          </form>
        </section>
      </main>
    )
  }

  return (
    <main className="dashboard">
      <header>
        <div className="header-brand">
          <div className="brand-mark small">M</div>
          <strong>MetaAnalyzer</strong>
        </div>
        <button className="text-button" onClick={logout} type="button">Sign out</button>
      </header>
      <div className="workspace">
        <aside>
          <p className="eyebrow">Workspace</p>
          <h2>Investigations</h2>
          <nav>
            <button className="nav-active" type="button">Overview</button>
          </nav>
        </aside>
        <section className="content">
          <div className="content-heading">
            <div>
              <p className="eyebrow">Case management</p>
              <h1>Investigations</h1>
            </div>
          </div>
          {error && <p className="error" role="alert">{error}</p>}
          <form className="create-card" onSubmit={createInvestigation}>
            <label>
              Investigation title
              <input name="title" required maxLength={200} placeholder="New investigation" />
            </label>
            <label>
              Description
              <textarea name="description" maxLength={4000} placeholder="Add case context" />
            </label>
            <button className="primary" disabled={busy} type="submit">
              {busy ? 'Creating...' : 'Create investigation'}
            </button>
          </form>
          <div className="investigation-grid">
            {investigations.map((investigation) => (
              <article key={investigation.id}>
                <span>#{investigation.id}</span>
                <h3>{investigation.title}</h3>
                <p>{investigation.description || 'No description'}</p>
              </article>
            ))}
            {investigations.length === 0 && (
              <p className="empty-state">No investigations yet. Create one to begin.</p>
            )}
          </div>
        </section>
      </div>
    </main>
  )
}
