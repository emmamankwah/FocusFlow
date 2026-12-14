const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

export const TOKEN_KEY = 'token'
export const SESSION_USER_KEY = 'focusflow-session-user'
export const PENDING_EMAIL_KEY = 'focusflow-pending-email'
export const RESET_EMAIL_KEY = 'focusflow-reset-email'

export function getToken() {
  return sessionStorage.getItem(TOKEN_KEY)
}

const unauthorizedListeners = new Set()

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

export function setToken(token) {
  // Remove tokens saved by older versions that supported persistent login.
  localStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(TOKEN_KEY)
  if (!token) return
  sessionStorage.setItem(TOKEN_KEY, token)
}

export function clearAuthenticatedSession() {
  setToken(null)
  for (const storage of [localStorage, sessionStorage]) {
    storage.removeItem(SESSION_USER_KEY)
  }
}

export function clearAllAuthState() {
  clearAuthenticatedSession()
  for (const storage of [localStorage, sessionStorage]) {
    storage.removeItem(PENDING_EMAIL_KEY)
    storage.removeItem(RESET_EMAIL_KEY)
  }
}

// Clear legacy persisted credentials as soon as the API module is loaded.
localStorage.removeItem(TOKEN_KEY)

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

export async function api(path, { method = 'GET', body, headers = {}, signal } = {}) {
  const config = {
    method,
    signal,
    headers: {
      Accept: 'application/json',
      ...headers,
    },
  }

  const token = getToken()
  if (token) config.headers.Authorization = `Bearer ${token}`

  if (body !== undefined) {
    if (body instanceof FormData) {
      config.body = body
    } else {
      config.headers['Content-Type'] = 'application/json'
      config.body = JSON.stringify(body)
    }
  }

  const res = await fetch(`${BASE_URL}${path}`, config)

  if (res.status === 204) return null

  const text = await res.text()
  let data = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }

  // Some endpoints report failures in the body while still returning 200.
  const bodyError =
    data && typeof data === 'object' && !Array.isArray(data)
      ? firstMessage(data.error)
      : null

  if (!res.ok || bodyError) {
    if (res.status === 401) {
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
