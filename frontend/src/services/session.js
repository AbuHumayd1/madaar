export async function loadSessionUser(request) {
  try {
    const user = await request('auth/me/')
    if (!Number.isInteger(user?.id) || typeof user.email !== 'string' || !user.email) {
      throw new Error('The server returned an unexpected account response.')
    }
    return user
  } catch (error) {
    if (error.status === 401 && error.data?.code !== 'session_expired') return null
    throw error
  }
}

export async function inspectSession(request) {
  try {
    const user = await loadSessionUser(request)
    return user ? { state: 'authenticated', user } : { state: 'anonymous' }
  } catch (error) {
    if (error.status === 401 && error.data?.code === 'session_expired') {
      return { state: 'expired', error }
    }
    return { state: 'unavailable', error }
  }
}

export function signInErrorKind(error) {
  if (error.status === 400 && error.data?.detail === 'Email or password is incorrect.') return 'credentials'
  if (error.status === 400) return 'email'
  if (error.status === 429) return 'throttled'
  if (!Number.isInteger(error?.status)) return 'connection'
  if (error.status >= 500) return 'server'
  return 'unavailable'
}

export function sessionVerificationErrorKind(error) {
  if (error.status === 401 && error.data?.code === 'session_expired') return 'expired'
  if (!Number.isInteger(error?.status)) return 'connection'
  if (error.status >= 500) return 'server'
  return 'unavailable'
}

export async function endSession(request, clearState) {
  try {
    await request('auth/logout/', { method: 'POST' })
  } catch (error) {
    // An expired server session is already signed out. Other failures must remain retryable.
    if (error.status !== 401) {
      if (error.status !== 403) throw error
      // SessionAuthentication may report an absent session as 403. Verify it;
      // a CSRF rejection with a still-active session must not pretend to log out.
      let expired = false
      try { await request('auth/me/') } catch (checkError) { expired = checkError.status === 401 }
      if (!expired) throw error
    }
  }
  clearState()
}

export async function candidateAccess(request, user, options = {}) {
  if (!user?.is_candidate) return false
  try {
    const context = await request('candidate/me/', options)
    return Number.isInteger(context?.candidate?.id) && Number.isInteger(context?.institution?.id)
  } catch (error) {
    if ([403, 404, 409].includes(error.status)) return false
    throw error
  }
}
