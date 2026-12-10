import { useState } from 'react'
import { Link } from 'react-router-dom'
import AuthBrand from '../../components/common/AuthBrand.jsx'
import Button from '../../components/common/Button.jsx'
import { apiFetch } from '../../services/api.js'
import './onboarding.css'

function passwordError(error) {
  const details = error?.data
  if (typeof details === 'string') return details
  if (Array.isArray(details)) return details.join(' ')
  if (details && typeof details === 'object') return Object.entries(details).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(' ') : value}`).join(' · ')
  return error?.message || 'We could not change your password. Check your details and try again.'
}

export default function PasswordChangePage() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState(false)

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const form = event.currentTarget
    if (!form.reportValidity()) return
    const fields = new FormData(form)
    setBusy(true)
    setError('')
    setSuccess(false)
    try {
      await apiFetch('auth/password/change/', {
        method: 'POST',
        body: {
          current_password: String(fields.get('current_password') || ''),
          new_password: String(fields.get('new_password') || ''),
          password_confirmation: String(fields.get('password_confirmation') || ''),
        },
      })
      form.reset()
      setSuccess(true)
    } catch (requestError) {
      setError(passwordError(requestError))
    } finally {
      setBusy(false)
    }
  }

  return <div className="public-page public-auth-page madaar-access">
    <AuthBrand />
    <section className="auth-form-panel"><div className="auth-form-wrap">
      <header className="setup-form-heading">
        <h1>Change your password</h1>
        <p>Choose a password only you know. Your current session will remain signed in.</p>
      </header>
      <form className="public-form" onSubmit={submit}>
        <label className="form-field"><span className="form-label">Current password</span><input className="form-control" type="password" name="current_password" autoComplete="current-password" maxLength={128} required /></label>
        <label className="form-field"><span className="form-label">New password</span><input className="form-control" type="password" name="new_password" autoComplete="new-password" maxLength={128} required /></label>
        <label className="form-field"><span className="form-label">Confirm new password</span><input className="form-control" type="password" name="password_confirmation" autoComplete="new-password" maxLength={128} required /></label>
        {error && <p className="auth-error" role="alert">{error}</p>}
        {success && <p className="form-success" role="status">Your password has been changed.</p>}
        <Button type="submit" className="auth-submit" loading={busy}>Change password</Button>
      </form>
      <p className="setup-help"><Link to="/workspace">Return to workspace</Link></p>
    </div></section>
  </div>
}
