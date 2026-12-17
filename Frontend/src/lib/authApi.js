import {
  PENDING_EMAIL_KEY,
  RESET_EMAIL_KEY,
  apiGet,
  apiPost,
  clearAllAuthState,
  clearAuthenticatedSession,
  ensureCsrfToken,
  getToken,
  markAuthInvalidated,
  notifyCrossTabLogout,
  refreshAccessToken,
  setToken,
} from '@/lib/api'
import { queryClient } from '@/lib/queryClient'

const normalizeEmail = (email = '') => email.trim()

// In-memory cached user profile for the active session.
let sessionUser = null

export function getSessionUser() {
  return sessionUser
}

export function setSessionUser(user) {
  sessionUser = user || null
}

export function getPendingEmail() {
  try {
    return sessionStorage.getItem(PENDING_EMAIL_KEY) || ''
  } catch {
    return ''
  }
}

export function getResetContext() {
  try {
    return { email: sessionStorage.getItem(RESET_EMAIL_KEY) || '' }
  } catch {
    return { email: '' }
  }
}

export async function signup(values) {
  const result = await apiPost('/auth/register', {
    firstName: values.firstName,
    lastName: values.lastName,
    username: values.username,
    email: normalizeEmail(values.email),
    password: values.password,
    confirmPassword: values.confirmPassword,
    user_type: values.user_type,
  })
  try {
    sessionStorage.setItem(PENDING_EMAIL_KEY, normalizeEmail(values.email))
  } catch {
    // Ignore storage errors.
  }
  return result
}

export async function login({ email, password }) {
  const result = await apiPost('/auth/login', {
    email: normalizeEmail(email),
    password,
  })
  setToken(result.access_token)

  try {
    const user = await apiGet('/auth/profile')
    setSessionUser(user)
    return user
  } catch (error) {
    clearSession()
    throw error
  }
}

export async function verifyEmail(email, otp) {
  const result = await apiPost('/auth/verify-otp', { email, otp })
  try {
    sessionStorage.removeItem(PENDING_EMAIL_KEY)
  } catch {
    // Ignore storage errors.
  }
  return result
}

export function resendVerification() {
  return apiPost('/auth/resend-otp', { email: getPendingEmail() })
}

export async function requestPasswordReset(email) {
  const normalizedEmail = normalizeEmail(email)
  const result = await apiPost('/auth/forgot-password', { email: normalizedEmail })
  try {
    sessionStorage.setItem(RESET_EMAIL_KEY, normalizedEmail)
  } catch {
    // Ignore storage errors.
  }
  return { ...result, email: normalizedEmail }
}

export async function resetPassword({ email, otp, password }) {
  const result = await apiPost('/auth/reset-password', {
    email,
    otp: otp.trim(),
    newPassword: password,
  })
  try {
    sessionStorage.removeItem(RESET_EMAIL_KEY)
  } catch {
    // Ignore storage errors.
  }
  return result
}

export function clearSession() {
  sessionUser = null
  clearAllAuthState()
  queryClient.clear()
}

export async function logout() {
  markAuthInvalidated()
  try {
    const csrf = await ensureCsrfToken()
    const headers = csrf ? { 'X-CSRF-Token': csrf } : {}
    if (getToken() || csrf) {
      await apiPost('/auth/logout', undefined, { headers })
    }
  } catch {
    // Best effort: always clear local state even if the server call fails.
  } finally {
    clearSession()
    notifyCrossTabLogout()
  }
}

export async function validateSession() {
  let token = getToken()
  if (!token) {
    token = await refreshAccessToken()
    if (!token) {
      sessionUser = null
      return null
    }
  }

  try {
    const user = await apiGet('/auth/profile')
    setSessionUser(user)
    return user
  } catch {
    sessionUser = null
    clearAuthenticatedSession()
    queryClient.clear()
    return null
  }
}
