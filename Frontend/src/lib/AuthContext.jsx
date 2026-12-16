import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { onUnauthorized } from '@/lib/api'
import {
  clearSession,
  getSessionUser,
  login as loginRequest,
  logout as logoutRequest,
  setSessionUser,
  validateSession,
} from '@/lib/authApi'
import { queryClient } from '@/lib/queryClient'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [status, setStatus] = useState('checking')
  const [user, setUserState] = useState(() => getSessionUser())

  const setUser = useCallback((nextUser) => {
    setSessionUser(nextUser)
    setUserState(nextUser)
  }, [])

  useEffect(() => {
    let active = true
    validateSession().then((profile) => {
      if (!active) return
      if (profile) {
        setUserState(profile)
        setStatus('authenticated')
      } else {
        setUserState(null)
        setStatus('anonymous')
      }
    })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    return onUnauthorized(() => {
      setSessionUser(null)
      queryClient.clear()
      setUserState(null)
      setStatus('anonymous')
    })
  }, [])

  const login = useCallback(async (credentials) => {
    const profile = await loginRequest(credentials)
    queryClient.clear()
    setUserState(profile)
    setStatus('authenticated')
    return profile
  }, [])

  const logout = useCallback(async () => {
    await logoutRequest()
    setUserState(null)
    setStatus('anonymous')
  }, [])

  const refreshUser = useCallback(async () => {
    const profile = await validateSession()
    if (profile) {
      setUserState(profile)
      setStatus('authenticated')
      return profile
    }
    clearSession()
    setUserState(null)
    setStatus('anonymous')
    return null
  }, [])

  const value = useMemo(
    () => ({
      status,
      user,
      isAuthenticated: status === 'authenticated',
      login,
      logout,
      refreshUser,
      setUser,
    }),
    [status, user, login, logout, refreshUser, setUser],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used inside an AuthProvider.')
  }
  return ctx
}
