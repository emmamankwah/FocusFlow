const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

export const TOKEN_KEY = 'token'
export const SESSION_USER_KEY = 'focusflow-session-user'
export const PENDING_EMAIL_KEY = 'focusflow-pending-email'
export const RESET_EMAIL_KEY = 'focusflow-reset-email'
export const CSRF_COOKIE_NAME = 'focusflow_csrf'

const BOARD_STORAGE_PREFIX = 'focusflow-dashboard-'

// Access and CSRF tokens are kept strictly in JavaScript memory (never in
// localStorage/sessionStorage). Persistent sessions rely on the HttpOnly
// rotating refresh cookie managed by the backend.
let accessToken = null
let csrfToken = null
let refreshPromise = null

const unauthorizedListeners = new Set()

export function getToken() {
  return accessToken
}

export function setToken(token) {
  accessToken = typeof token === 'string' && token.trim() ? token.trim() : null
  // Scrub any legacy persisted credentials from older builds.
  for (const storage of [localStorage, sessionStorage]) {
    try {
      storage.removeItem(TOKEN_KEY)
    } catch {
      // Ignore storage access errors in private browsing modes.
    }
  }
}

export function readCsrfCookie() {
  if (typeof document === 'undefined' || !document.cookie) return ''
  const target = `${CSRF_COOKIE_NAME}=`
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    if (trimmed.startsWith(target)) {
      try {
        return decodeURIComponent(trimmed.slice(target.length)).trim()
      } catch {
        return trimmed.slice(target.length).trim()
      }
    }
  }
  return ''
}

export function getCsrfToken() {
  return readCsrfCookie() || csrfToken || ''
}

export function setCsrfToken(token) {
  csrfToken = typeof token === 'string' && token.trim() ? token.trim() : null
}

function captureCsrfFromResponse(res) {
  const headerToken = res.headers?.get?.('X-CSRF-Token')
  if (headerToken && headerToken.trim()) {
    setCsrfToken(headerToken)
    return
  }
  const cookieToken = readCsrfCookie()
  if (cookieToken) {
    setCsrfToken(cookieToken)
  }
}

export async function ensureCsrfToken() {
  const existing = getCsrfToken()
  if (existing) return existing

  try {
    const res = await fetch(`${BASE_URL}/auth/csrf`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })
    if (!res.ok) return ''
    const data = await res.json().catch(() => null)
    const token = typeof data?.csrf_token === 'string' ? data.csrf_token.trim() : ''
    if (token) setCsrfToken(token)
    return token
  } catch {
    return ''
  }
}

export function onUnauthorized(listener) {
  unauthorizedListeners.add(listener)
  return () => unauthorizedListeners.delete(listener)
}

function notifyUnauthorized() {
  for (const listener of unauthorizedListeners) {
    try {
      listener()
    } catch {
      // A failing listener must not break the request that reported the 401.
    }
  }
}

export function clearBoardStorage() {
  try {
    const keysToRemove = []
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i)
      if (key && key.startsWith(BOARD_STORAGE_PREFIX)) {
        keysToRemove.push(key)
      }
    }
    for (const key of keysToRemove) {
      localStorage.removeItem(key)
    }
  } catch {
    // Ignore storage access errors.
  }
}

export function clearAuthenticatedSession() {
  setToken(null)
  setCsrfToken(null)
  clearBoardStorage()
  for (const storage of [localStorage, sessionStorage]) {
    try {
      storage.removeItem(SESSION_USER_KEY)
    } catch {
      // Ignore storage access errors.
    }
  }
}

export function clearAllAuthState() {
  clearAuthenticatedSession()
  for (const storage of [localStorage, sessionStorage]) {
    try {
      storage.removeItem(PENDING_EMAIL_KEY)
      storage.removeItem(RESET_EMAIL_KEY)
    } catch {
      // Ignore storage access errors.
    }
  }
}

// Clear legacy persisted credentials immediately on module load.
for (const storage of [localStorage, sessionStorage]) {
  try {
    storage.removeItem(TOKEN_KEY)
    storage.removeItem(SESSION_USER_KEY)
  } catch {
    // Ignore storage access errors.
  }
}

function firstMessage(value) {
  return typeof value === 'string' && value.trim() ? value : null
}

// The backend answers with `{"error": "..."}`, FastAPI validation failures with
// `{"detail": [...]}`, and plain HTTP errors with a status code. Reduce all of
// them to one readable sentence.
function errorMessage(data, status) {
  if (data && typeof data === 'object') {
    if (Array.isArray(data.detail)) {
      const messages = data.detail
        .map((item) => firstMessage(item?.msg) || firstMessage(item?.message))
        .filter(Boolean)
      if (messages.length) return messages.join(' ')
    }

    return (
      firstMessage(data.detail) ||
      firstMessage(data.error) ||
      firstMessage(data.message) ||
      `Request failed with status ${status}`
    )
  }

  return firstMessage(data) || `Request failed with status ${status}`
}

const NO_REFRESH_PATHS = new Set([
  '/auth/login',
  '/auth/refresh',
  '/auth/logout',
  '/auth/register',
  '/auth/verify-otp',
  '/auth/resend-otp',
  '/auth/forgot-password',
  '/auth/reset-password',
  '/auth/verify-reset-otp',
])

const STATE_CHANGING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

/**
 * Single-flight refresh-token rotation. Concurrent callers share one network
 * request so rotating refresh tokens cannot trigger false reuse detection.
 */
export async function refreshAccessToken() {
  if (refreshPromise) return refreshPromise

  refreshPromise = (async () => {
    const csrf = await ensureCsrfToken()
    if (!csrf) {
      setToken(null)
      return null
    }

    try {
      const res = await fetch(`${BASE_URL}/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'X-CSRF-Token': csrf,
        },
      })

      captureCsrfFromResponse(res)

      if (!res.ok) {
        setToken(null)
        return null
      }

      const contentType = (res.headers.get('content-type') || '').toLowerCase()
      if (!contentType.includes('application/json')) {
        setToken(null)
        return null
      }

      const data = await res.json().catch(() => null)
      const nextToken =
        typeof data?.access_token === 'string' && data.access_token.trim()
          ? data.access_token.trim()
          : null

      if (!nextToken) {
        setToken(null)
        return null
      }

      setToken(nextToken)
      return nextToken
    } catch {
      setToken(null)
      return null
    }
  })()

  try {
    return await refreshPromise
  } finally {
    refreshPromise = null
  }
}

export async function api(
  path,
  { method = 'GET', body, headers = {}, signal, _retried = false } = {},
) {
  const upperMethod = method.toUpperCase()
  const config = {
    method: upperMethod,
    signal,
    credentials: 'include',
    headers: {
      Accept: 'application/json',
      ...headers,
    },
  }

  const token = getToken()
  if (token) config.headers.Authorization = `Bearer ${token}`

  if (STATE_CHANGING_METHODS.has(upperMethod)) {
    const csrf = getCsrfToken()
    if (csrf && !config.headers['X-CSRF-Token']) {
      config.headers['X-CSRF-Token'] = csrf
    }
  }

  if (body !== undefined) {
    if (body instanceof FormData) {
      config.body = body
    } else {
      config.headers['Content-Type'] = 'application/json'
      config.body = JSON.stringify(body)
    }
  }

  const res = await fetch(`${BASE_URL}${path}`, config)
  captureCsrfFromResponse(res)

  if (res.status === 204) return null

  const contentType = (res.headers.get('content-type') || '').toLowerCase()
  const text = await res.text()
  let data = null
  let parsedJson = false

  if (text) {
    try {
      data = JSON.parse(text)
      parsedJson = true
    } catch {
      data = text
    }
  }

  // Reject HTML SPA fallbacks or unexpected non-JSON 2xx responses so callers
  // never mistake an index.html page for valid API data.
  if (res.ok && text && (!parsedJson || contentType.includes('text/html'))) {
    const error = new Error('Unexpected response from server.')
    error.status = 502
    error.data = null
    throw error
  }

  // Some endpoints report failures in the body while still returning 200.
  const bodyError =
    data && typeof data === 'object' && !Array.isArray(data)
      ? firstMessage(data.error)
      : null

  if (!res.ok || bodyError) {
    if (res.status === 401 && !_retried && !NO_REFRESH_PATHS.has(path)) {
      const refreshed = await refreshAccessToken()
      if (refreshed) {
        return api(path, { method: upperMethod, body, headers, signal, _retried: true })
      }
      clearAuthenticatedSession()
      notifyUnauthorized()
    } else if (res.status === 401 && !NO_REFRESH_PATHS.has(path)) {
      clearAuthenticatedSession()
      notifyUnauthorized()
    }

    const error = new Error(errorMessage(data, res.status))
    error.status = res.status
    error.data = data
    throw error
  }

  return data
}

export const apiGet = (path, options) => api(path, { ...options, method: 'GET' })
export const apiPost = (path, body, options) => api(path, { ...options, method: 'POST', body })
export const apiPut = (path, body, options) => api(path, { ...options, method: 'PUT', body })
export const apiPatch = (path, body, options) => api(path, { ...options, method: 'PATCH', body })
export const apiDelete = (path, options) => api(path, { ...options, method: 'DELETE' })
