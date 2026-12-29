import { useEffect, useState } from 'react'
import { useAuth } from '../context/AuthContext.jsx'
import { apiFetch } from '../services/api.js'

export default function useLearnerIntelligenceAccess(enabled) {
  const { user } = useAuth()
  const [state, setState] = useState({user: null, allowed: false})
  const id = user?.id
  useEffect(() => {
    if (!enabled || !id) return
    const controller = new AbortController()
    setState({user:id, allowed:false})
    apiFetch('learner-intelligence/access/', {signal: controller.signal, cache:'no-store'}).then(data => {
      if (!controller.signal.aborted) setState({user:id, allowed:data.allowed === true})
    }).catch(() => {
      if (!controller.signal.aborted) setState({user:id, allowed:false})
    })
    return () => controller.abort()
  }, [enabled, id])
  return Boolean(enabled && id && state.user === id && state.allowed)
}
