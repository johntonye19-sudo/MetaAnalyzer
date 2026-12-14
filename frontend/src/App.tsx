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

type EvidenceRecord = {
  id: number
  original_filename: string
  size_bytes: number
  sha256: string
  analysis_status: string
  extracted_metadata: Record<string, unknown> | null
  analysis_error: string | null
}

type AuditEvent = {
  id: number
  event_type: string
  evidence_id: number | null
  event_data: Record<string, unknown>
  event_hash: string
  created_at: string
}

type AuditVerification = {
  is_valid: boolean
  event_count: number
  first_invalid_event_id: number | null
}

const API_URL = ''

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  accessToken?: string,
): Promise<T> {
  const headers = new Headers(options.headers)
  if (typeof options.body === 'string') headers.set('Content-Type', 'application/json')
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)

  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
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
  const [evidenceByInvestigation, setEvidenceByInvestigation] = useState<Record<number, EvidenceRecord[]>>({})
  const [auditByInvestigation, setAuditByInvestigation] = useState<Record<number, AuditEvent[]>>({})
  const [auditVerification, setAuditVerification] = useState<Record<number, AuditVerification>>({})
  const [verifyingInvestigation, setVerifyingInvestigation] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (tokens) localStorage.setItem('metaanalyzer_tokens', JSON.stringify(tokens))
    else localStorage.removeItem('metaanalyzer_tokens')
  }, [tokens])

  useEffect(() => {
    if (!tokens || !Object.values(evidenceByInvestigation).flat().some(
      (item) => item.analysis_status === 'queued' || item.analysis_status === 'processing',
    )) return

    let cancelled = false
    const timer = window.setInterval(async () => {
      try {
        const [evidenceLists, auditLists] = await Promise.all([
          Promise.all(
            investigations.map(async (investigation) => [
              investigation.id,
              await apiRequest<EvidenceRecord[]>(
                `/api/investigations/${investigation.id}/evidence`,
                {},
                tokens.access_token,
              ),
            ] as const),
          ),
          Promise.all(
            investigations.map(async (investigation) => [
              investigation.id,
              await apiRequest<AuditEvent[]>(
                `/api/investigations/${investigation.id}/audit-events`,
                {},
                tokens.access_token,
              ),
            ] as const),
          ),
        ])
        if (!cancelled) {
          setEvidenceByInvestigation(Object.fromEntries(evidenceLists))
          setAuditByInvestigation(Object.fromEntries(auditLists))
          setAuditVerification({})
        }
      } catch (reason) {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not refresh analysis status')
      }
    }, 3000)

    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [tokens, investigations, evidenceByInvestigation])

  useEffect(() => {
    if (!tokens) return

    let cancelled = false
    async function loadWorkspace() {
      try {
        const cases = await apiRequest<Investigation[]>('/api/investigations', {}, tokens!.access_token)
        const [evidenceLists, auditLists] = await Promise.all([
          Promise.all(cases.map(async (investigation) => [
            investigation.id,
            await apiRequest<EvidenceRecord[]>(
              `/api/investigations/${investigation.id}/evidence`,
              {},
              tokens!.access_token,
            ),
          ] as const)),
          Promise.all(cases.map(async (investigation) => [
            investigation.id,
            await apiRequest<AuditEvent[]>(
              `/api/investigations/${investigation.id}/audit-events`,
              {},
              tokens!.access_token,
            ),
          ] as const)),
        ])
        if (!cancelled) {
          setInvestigations(cases)
          setEvidenceByInvestigation(Object.fromEntries(evidenceLists))
          setAuditByInvestigation(Object.fromEntries(auditLists))
          setAuditVerification({})
        }
      } catch (reason) {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not load investigations')
      }
    }

    void loadWorkspace()
    return () => { cancelled = true }
  }, [tokens])

  async function refreshAuditTrail(investigationId: number) {
    if (!tokens) return
    try {
      const events = await apiRequest<AuditEvent[]>(
        `/api/investigations/${investigationId}/audit-events`,
        {},
        tokens.access_token,
      )
      setAuditByInvestigation((current) => ({ ...current, [investigationId]: events }))
      setAuditVerification((current) => {
        const next = { ...current }
        delete next[investigationId]
        return next
      })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not refresh audit trail')
    }
  }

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
    const formElement = event.currentTarget
    const form = new FormData(formElement)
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
      formElement.reset()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create investigation')
    } finally {
      setBusy(false)
    }
  }

  async function uploadEvidence(event: FormEvent<HTMLFormElement>, investigationId: number) {
    event.preventDefault()
    if (!tokens) return
    const formElement = event.currentTarget
    const form = new FormData(formElement)
    if (!(form.get('file') instanceof File)) return

    setBusy(true)
    setError('')
    try {
      const evidence = await apiRequest<EvidenceRecord>(
        `/api/investigations/${investigationId}/evidence`,
        { method: 'POST', body: form },
        tokens.access_token,
      )
      setEvidenceByInvestigation((current) => ({
        ...current,
        [investigationId]: [evidence, ...(current[investigationId] || [])],
      }))
      formElement.reset()
      await refreshAuditTrail(investigationId)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not upload evidence')
    } finally {
      setBusy(false)
    }
  }

  async function downloadEvidence(investigationId: number, evidence: EvidenceRecord) {
    if (!tokens) return
    setError('')
    try {
      const response = await fetch(
        `/api/investigations/${investigationId}/evidence/${evidence.id}/download`,
        { headers: { Authorization: `Bearer ${tokens.access_token}` } },
      )
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        throw new Error(body.detail || `Download failed with status ${response.status}`)
      }

      const objectUrl = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = evidence.original_filename
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
      await refreshAuditTrail(investigationId)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not download evidence')
    }
  }

  async function verifyAuditTrail(investigationId: number) {
    if (!tokens) return
    setVerifyingInvestigation(investigationId)
    setError('')
    try {
      const result = await apiRequest<AuditVerification>(
        `/api/investigations/${investigationId}/audit-events/verify`,
        {},
        tokens.access_token,
      )
      setAuditVerification((current) => ({ ...current, [investigationId]: result }))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not verify audit trail')
    } finally {
      setVerifyingInvestigation(null)
    }
  }

  function logout() {
    setTokens(null)
    setInvestigations([])
    setEvidenceByInvestigation({})
    setAuditByInvestigation({})
    setAuditVerification({})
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
                <form className="evidence-form" onSubmit={(event) => uploadEvidence(event, investigation.id)}>
                  <label>
                    Add evidence
                    <input name="file" type="file" required />
                  </label>
                  <button className="primary" disabled={busy} type="submit">
                    {busy ? 'Uploading...' : 'Upload'}
                  </button>
                </form>
                <ul className="evidence-list">
                  {(evidenceByInvestigation[investigation.id] || []).map((evidence) => (
                    <li key={evidence.id}>
                      <strong>{evidence.original_filename}</strong>
                      <span>{formatBytes(evidence.size_bytes)} · SHA-256 {evidence.sha256.slice(0, 12)}…</span>
                      <small>Analysis {evidence.analysis_status.replace(/_/g, ' ')}</small>
                      <button
                        className="text-button evidence-download"
                        onClick={() => void downloadEvidence(investigation.id, evidence)}
                        type="button"
                      >
                        Verify & download original
                      </button>
                      {evidence.analysis_error && <small className="error">{evidence.analysis_error}</small>}
                      {evidence.extracted_metadata && (
                        <details>
                          <summary>Extracted metadata</summary>
                          <dl>
                            {Object.entries(evidence.extracted_metadata).slice(0, 8).map(([key, value]) => (
                              <div key={key}>
                                <dt>{key}</dt>
                                <dd>{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
                              </div>
                            ))}
                          </dl>
                        </details>
                      )}
                    </li>
                  ))}
                </ul>
                <details className="audit-details">
                  <summary>Evidence audit trail ({(auditByInvestigation[investigation.id] || []).length})</summary>
                  <button
                    className="text-button audit-verify"
                    disabled={verifyingInvestigation === investigation.id}
                    onClick={() => void verifyAuditTrail(investigation.id)}
                    type="button"
                  >
                    {verifyingInvestigation === investigation.id ? 'Verifying...' : 'Verify chain'}
                  </button>
                  <button
                    className="text-button audit-verify"
                    onClick={() => void refreshAuditTrail(investigation.id)}
                    type="button"
                  >
                    Refresh trail
                  </button>
                  {auditVerification[investigation.id] && (
                    <small className={auditVerification[investigation.id].is_valid ? 'audit-valid' : 'error'}>
                      {auditVerification[investigation.id].is_valid
                        ? `Chain valid · ${auditVerification[investigation.id].event_count} events`
                        : `Chain invalid at event ${auditVerification[investigation.id].first_invalid_event_id}`}
                    </small>
                  )}
                  <ol>
                    {(auditByInvestigation[investigation.id] || []).map((auditEvent) => (
                      <li key={auditEvent.id}>
                        <strong>{auditEvent.event_type.replace(/\./g, ' ')}</strong>
                        <span>{new Date(auditEvent.created_at).toLocaleString()}</span>
                        <small>SHA-256 {auditEvent.event_hash.slice(0, 12)}…</small>
                      </li>
                    ))}
                  </ol>
                </details>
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

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
