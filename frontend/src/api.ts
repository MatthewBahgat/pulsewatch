export type AuthenticatedUser = { id: string; email: string; created_at: string }
export type AuthSession = { access_token: string; token_type: 'bearer'; user: AuthenticatedUser }

let accessToken: string | null = null
let refreshInFlight: Promise<AuthSession | null> | null = null

export function setAccessToken(value: string | null) {
  accessToken = value
}

export async function refreshSession(): Promise<AuthSession | null> {
  if (refreshInFlight) return refreshInFlight
  const request = fetch('/api/v1/auth/refresh', { method: 'POST', credentials: 'include' })
    .then(async (response) => {
      if (!response.ok) {
        accessToken = null
        return null
      }
      const session = (await response.json()) as AuthSession
      accessToken = session.access_token
      return session
    })
    .catch(() => {
      accessToken = null
      return null
    })
    .finally(() => {
      if (refreshInFlight === request) refreshInFlight = null
    })
  refreshInFlight = request
  return request
}

export async function startLocalSession(): Promise<AuthSession> {
  const response = await fetch('/api/v1/auth/local', { method: 'POST', credentials: 'include' })
  const body = (await response.json()) as AuthSession & { detail?: string }
  if (!response.ok) throw new Error(body.detail ?? 'Could not open the local workspace')
  accessToken = body.access_token
  return body
}

export async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.pathname : input.url
  const headers = new Headers(init.headers)
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  const options = { ...init, headers, credentials: 'include' as RequestCredentials }
  let response = await fetch(input, options)
  if (response.status !== 401 || !url.startsWith('/api/v1/') || url.startsWith('/api/v1/auth/')) return response

  const previousToken = accessToken
  const session = await refreshSession()
  if (!session) {
    window.dispatchEvent(new Event('pulsewatch-auth-expired'))
    return response
  }
  if (session.access_token === previousToken && !accessToken) return response
  headers.set('Authorization', `Bearer ${session.access_token}`)
  response = await fetch(input, { ...options, headers })
  if (response.status === 401) window.dispatchEvent(new Event('pulsewatch-auth-expired'))
  return response
}
