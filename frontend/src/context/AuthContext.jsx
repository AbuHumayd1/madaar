import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { apiFetch, clearSessionContext, setInstitutionContext } from '../services/api.js'
import { endSession, inspectSession, loadSessionUser } from '../services/session.js'
import { registerAccount } from '../services/onboarding.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const sessionVersion = useRef(0)

  const refreshUser = useCallback(async () => {
    const version = ++sessionVersion.current
    setLoading(true)
    setError(null)
    try {
      const currentUser = await loadSessionUser(apiFetch)
      if (version !== sessionVersion.current) return null
      setError(null)
      if (!currentUser) setInstitutionContext(null)
      setUser(currentUser)
      return currentUser
    } catch (error) {
      if (version !== sessionVersion.current) return null
      if (error.status === 401) {
        setInstitutionContext(null)
        setUser(null)
        setError(error.data?.code === 'session_expired' ? error : null)
        return null
      }
      setError(error)
      return null
    } finally {
      if (version === sessionVersion.current) setLoading(false)
    }
  }, [])

  const revalidateSession = useCallback(async () => {
    const version = ++sessionVersion.current
    const result = await inspectSession(apiFetch)
    if (version !== sessionVersion.current) return 'stale'
    if (result.state === 'expired') {
      clearSessionContext()
      setUser(null)
      setError(result.error)
      return result.state
    }
    if (result.state === 'anonymous') {
      clearSessionContext()
      setUser(null)
      setError(null)
      return result.state
    }
    if (result.state === 'unavailable') {
      setError(result.error)
      return result.state
    }
    setUser(result.user)
    setError(null)
    return result.state
  }, [])

  useEffect(() => { refreshUser() }, [refreshUser])

  const signIn = useCallback(async (credentials) => {
    // Explicit sign-in supersedes any outstanding anonymous session check.
    sessionVersion.current += 1
    setLoading(false)
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), 100_000)
    let data
    try {
      data = await apiFetch('auth/login/', { method: 'POST', body: credentials, signal: controller.signal })
    } finally {
      clearTimeout(timeout)
    }
    if (!data?.user || typeof data.user.id !== 'number') throw new Error('The server returned an unexpected sign-in response.')
    sessionVersion.current += 1
    setLoading(false)
    setInstitutionContext(null)
    setUser(data.user)
    setError(null)
    return data.user
  }, [])

  const register = useCallback(async (fields) => {
    const registeredUser = await registerAccount(apiFetch, fields)
    sessionVersion.current += 1
    setLoading(false)
    setInstitutionContext(null)
    setUser(registeredUser)
    setError(null)
    return registeredUser
  }, [])

  const signOut = useCallback(async () => {
    await endSession(apiFetch, () => {
      sessionVersion.current += 1
      clearSessionContext()
      setUser(null)
      setLoading(false)
      setError(null)
    })
  }, [])

  const value = useMemo(() => ({ user, loading, error, refreshUser, revalidateSession, signIn, signOut, register }), [user, loading, error, refreshUser, revalidateSession, signIn, signOut, register])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth must be used within AuthProvider.')
  return auth
}

export function useOptionalAuth() {
  return useContext(AuthContext)?.user ?? null
}
