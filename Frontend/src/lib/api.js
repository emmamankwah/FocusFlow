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
let authEpoch = 0
let sessionInvalidated = false
let loggedOutAt = 0

const AUTH_CHANNEL_NAME = 'focusflow-auth'
const REFRESH_LOCK_NAME = 'focusflow-auth-refresh'
const REFRESH_MARKER_KEY = 'focusflow-auth-refresh-at'
let authChannel = null
let lastCrossTabRefreshAt = 0
const refreshWaiters = new Set()

const unauthorizedListeners = new Set()

function resolveRefreshWaiters() {
  for (const resolve of refreshWaiters) {
    resolve()
  }
  refreshWaiters.clear()
}

function readCrossTabRefreshAt() {
  try {
    const raw = localStorage.getItem(REFRESH_MARKER_KEY)
    const parsed = raw ? Number(raw) : 0
    return Number.isFinite(parsed) ? parsed : 0
  } catch {
    return 0
  }
}

function writeCrossTabRefreshAt(ts) {
  try {
    localStorage.setItem(REFRESH_MARKER_KEY, String(ts))
  } catch {
    // Ignore storage access errors in private browsing modes.
  }
}

function getAuthChannel() {
  if (authChannel) return authChannel
  if (typeof BroadcastChannel === 'undefined') return null
  try {
    authChannel = new BroadcastChannel(AUTH_CHANNEL_NAME)
    authChannel.addEventListener('message', (event) => {
      const msg = event?.data
      if (!msg || typeof msg !== 'object') return
      if (msg.type === 'token-refreshed') {
        if (sessionInvalidated) {
          resolveRefreshWaiters()
          return
        }
        if (loggedOutAt > 0 && (typeof msg.sentAt !== 'number' || msg.sentAt <= loggedOutAt)) {
          resolveRefreshWaiters()
          return
        }
        const nextToken =
          typeof msg.accessToken === 'string' && msg.accessToken.trim()
            ? msg.accessToken.trim()
            : null
        if (!nextToken) {
          resolveRefreshWaiters()
          return
        }
        _applyAccessToken(nextToken)
        if (typeof msg.csrfToken === 'string' && msg.csrfToken.trim()) {
          setCsrfToken(msg.csrfToken)
        }
        lastCrossTabRefreshAt = Date.now()
        resolveRefreshWaiters()
      } else if (msg.type === 'logged-out') {
        clearAuthenticatedSession()
        notifyUnauthorized()
      }
    })
  } catch {
    authChannel = null
  }
  return authChannel
}

getAuthChannel()

function broadcastAuthMessage(payload) {
  try {
    getAuthChannel()?.postMessage(payload)
  } catch {
    // Ignore channel errors in restricted browser contexts.
  }
}

export function markAuthInvalidated() {
  authEpoch += 1
  sessionInvalidated = true
  loggedOutAt = Date.now()
  resolveRefreshWaiters()
}

export function notifyCrossTabLogout() {
  broadcastAuthMessage({ type: 'logged-out', sentAt: Date.now() })
}

export function getToken() {
  return accessToken
}

function _applyAccessToken(token) {
  const normalized = typeof token === 'string' && token.trim() ? token.trim() : null
  accessToken = normalized
  // Scrub any legacy persisted credentials from older builds.
  for (const storage of [localStorage, sessionStorage]) {
    try {
      storage.removeItem(TOKEN_KEY)
    } catch {
      // Ignore storage access errors in private browsing modes.
    }
  }
  return normalized
}

export function setToken(token) {
  const normalized = _applyAccessToken(token)
  if (normalized) {
    sessionInvalidated = false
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
  markAuthInvalidated()
  setToken(null)
  setCsrfToken(null)
  clearBoardStorage()
  for (const storage of [localStorage, sessionStorage]) {
    try {
      storage.removeItem(SESSION_USER_KEY)
      storage.removeItem(REFRESH_MARKER_KEY)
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

async function runWithRefreshLock(fn) {
  if (
    typeof navigator !== 'undefined' &&
    typeof navigator.locks?.request === 'function'
  ) {
    try {
      return await navigator.locks.request(REFRESH_LOCK_NAME, fn)
    } catch (err) {
      if (err?.name === 'SecurityError' || err?.name === 'NotSupportedError') {
        return fn()
      }
      throw err
    }
  }
  return fn()
}

/**
 * Single-flight refresh-token rotation across both concurrent in-tab callers
 * and sibling tabs (via Web Locks + BroadcastChannel) so rotating refresh
 * tokens cannot trigger false reuse detection.
 */
export async function refreshAccessToken() {
  if (refreshPromise) return refreshPromise

  const startedAt = Date.now()
  const epochAtStart = authEpoch
  const tokenBeforeRefresh = getToken()

  refreshPromise = runWithRefreshLock(async () => {
    await Promise.resolve()
    if (authEpoch !== epochAtStart) {
      return null
    }

    // If a sibling tab completed a refresh while we waited for the lock but
    // its BroadcastChannel message is still queued in the event loop, wait
    // briefly for it instead of issuing a second /auth/refresh call.
    if (
      getAuthChannel() &&
      readCrossTabRefreshAt() >= startedAt &&
      lastCrossTabRefreshAt < startedAt &&
      getToken() === tokenBeforeRefresh
    ) {
      await new Promise((resolve) => {
        const done = () => {
          clearTimeout(timer)
          refreshWaiters.delete(done)
          resolve()
        }
        const timer = setTimeout(done, 150)
        refreshWaiters.add(done)
      })
    }

    if (authEpoch !== epochAtStart) {
      return null
    }

    const currentToken = getToken()
    if (
      currentToken &&
      (currentToken !== tokenBeforeRefresh || lastCrossTabRefreshAt >= startedAt)
    ) {
      return currentToken
    }

    const clearIfUnchanged = () => {
      if (authEpoch === epochAtStart && getToken() === tokenBeforeRefresh) {
        setToken(null)
      }
    }

    const csrf = await ensureCsrfToken()
    if (authEpoch !== epochAtStart) {
      return null
    }
    if (!csrf) {
      clearIfUnchanged()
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
        clearIfUnchanged()
        return null
      }

      const contentType = (res.headers.get('content-type') || '').toLowerCase()
      if (!contentType.includes('application/json')) {
        clearIfUnchanged()
        return null
      }

      const data = await res.json().catch(() => null)
      const nextToken =
        typeof data?.access_token === 'string' && data.access_token.trim()
          ? data.access_token.trim()
          : null

      if (!nextToken || authEpoch !== epochAtStart) {
        if (!nextToken) clearIfUnchanged()
        return null
      }

      const sentAt = Date.now()
      setToken(nextToken)
      writeCrossTabRefreshAt(sentAt)
      broadcastAuthMessage({
        type: 'token-refreshed',
        accessToken: nextToken,
        csrfToken: getCsrfToken(),
        sentAt,
      })
      return nextToken
    } catch {
      clearIfUnchanged()
      return null
    }
  })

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
      const latestToken = getToken()
      if (latestToken && latestToken !== token) {
        return api(path, { method: upperMethod, body, headers, signal, _retried: true })
      }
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
