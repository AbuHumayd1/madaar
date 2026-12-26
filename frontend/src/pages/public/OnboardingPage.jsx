import { useRef, useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { PublicLocaleTree, translatePublicText, usePublicLocale } from '../../context/PublicLocaleContext.jsx'
import { apiFetch } from '../../services/api.js'
import { createWorkspace, setupEntry, onboardingDestination } from '../../services/onboarding.js'
import Button from '../../components/common/Button.jsx'
import Icon from '../../components/common/Icon.jsx'
import LogoWordmark from '../../components/common/LogoWordmark.jsx'
import LoadingState from '../../components/common/LoadingState.jsx'
import './onboarding.css'
import AuthBrand from '../../components/common/AuthBrand.jsx'
import './workspace-pricing.css'
import { workspacePlans, planName, readRequestedPlan, acquisitionSearch } from '../../utils/requestedPlan.js'
import { subscriptionPath } from '../../services/subscriptions.js'

const types = [
  ['school', 'School / College'], ['training', 'Course / Training Provider'],
  ['professional_exam', 'Professional / Certification Exams'], ['madrasah', 'Madrasah / Islamic Institute'],
  ['cbt', 'CBT / Tutorial Centre'], ['competition', 'Competition / Educational Programme'], ['other', 'Other'],
  ['ngo', 'NGO / Educational Organisation'], ['higher_education', 'University / Higher Institution'],
]
const fieldErrors = {
  first_name: 'Enter your first name.', last_name: 'Enter your last name.',
  email: 'Enter a valid email address.', password: 'Choose a stronger password: at least 8 characters, not common, numeric-only or similar to your details.',
  password_confirmation: 'Passwords must match.', name: 'Enter a workspace name (up to 200 characters).',
  institution_type: 'Choose a workspace type.', phone: 'Enter a phone number with no more than 32 characters.',
  timezone: 'Choose a valid time zone.',
  requested_plan: 'Choose a valid workspace plan.',
}

function defaultTimezone() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Africa/Lagos' } catch { return 'Africa/Lagos' }
}

function SetupField({ name, label, errors, children, hint }) {
  return <PublicLocaleTree><div className="form-field">
    <label className="form-label" htmlFor={`setup-${name}`}>{label}</label>
    {children}
    {hint && <small className="form-hint" id={`setup-${name}-hint`}>{hint}</small>}
    {errors[name] && <small className="onboarding-field-error" id={`setup-${name}-error`}>{errors[name]}</small>}
  </div></PublicLocaleTree>
}

function SetupPasswordInput({ input, confirmation = false }) {
  const [visible, setVisible] = useState(false)
  const { locale } = usePublicLocale()
  const label = confirmation
    ? (visible ? 'Hide confirmation password' : 'Show confirmation password')
    : (visible ? 'Hide password' : 'Show password')
  return <div className="setup-password">
    <input {...input} type={visible ? 'text' : 'password'} />
    <button type="button" aria-controls={input.id} aria-label={locale === 'ar' ? translatePublicText(label) : label}
      onClick={() => setVisible(previous => !previous)}>
      <Icon name={visible ? 'eyeOff' : 'eye'} size={20} />
    </button>
  </div>
}

export default function OnboardingPage({ registration = false }) {
  const { user, loading, error: authError, register, refreshUser } = useAuth()
  const workspace = useWorkspace()
  const navigate = useNavigate()
  const [search, setSearch] = useSearchParams()
  const selection = readRequestedPlan(search.toString())
  const selectedSearch = acquisitionSearch(search.toString())
  const setupDestination = `/setup${selectedSearch}`
  const setupReturn = { from: { pathname: '/setup', search: selectedSearch } }
  function changePlan(value) {
    const next = new URLSearchParams(search)
    if (value) next.set('plan', value); else next.delete('plan')
    setSearch(next, { replace: true })
  }
  const { locale } = usePublicLocale()
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState({})
  const [message, setMessage] = useState('')
  const [expired, setExpired] = useState(false)
  const [created, setCreated] = useState(null)
  const inFlight = useRef(false)
  const accountId = useRef(user?.id)
  accountId.current = user?.id
  const timezone = useRef(defaultTimezone()).current
  const zones = [...new Set([timezone, 'Africa/Lagos', 'Africa/Cairo', 'Europe/London', 'Asia/Riyadh', 'America/New_York', 'UTC'])]
  const createdId = created && user && created.userId === user.id ? created.id : null
  const entry = setupEntry({ user, loading, error: authError }, workspace, busy || Boolean(createdId))
  const inputProps = (name, extra = {}) => ({
    id: `setup-${name}`, name, className: 'form-control',
    'aria-invalid': errors[name] ? true : undefined,
    'aria-describedby': [errors[name] && `setup-${name}-error`, extra.hint && `setup-${name}-hint`].filter(Boolean).join(' ') || undefined,
    ...Object.fromEntries(Object.entries(extra).filter(([key]) => key !== 'hint')),
  })

  async function submit(event) {
    event.preventDefault()
    if (inFlight.current) return
    if (selection.invalid) { setMessage('Choose a valid workspace plan.'); return }
    const form = event.currentTarget
    if (!form.reportValidity()) return
    const fields = Object.fromEntries(new FormData(form))
    if (!user && fields.password !== fields.password_confirmation) {
      setErrors({ password_confirmation: fieldErrors.password_confirmation })
      setMessage('Please check the highlighted fields.')
      form.elements.password_confirmation.focus()
      return
    }
    inFlight.current = true
    setBusy(true); setErrors({}); setMessage('')
    const userId = user?.id
    let confirmedId = createdId
    let invalidField = null
    try {
      if (!user) {
        await register(fields)
        form.reset()
        navigate(setupDestination, { replace: true })
      } else {
        if (!confirmedId) {
          confirmedId = await createWorkspace(apiFetch, { ...fields, requested_plan: selection.plan })
          if (accountId.current !== userId) return
          setCreated({ userId, id: confirmedId })
        }
        await workspace.refreshAndSelect(confirmedId)
        if (accountId.current === userId) navigate(subscriptionPath(confirmedId), { replace: true })
      }
    } catch (error) {
      if (userId && accountId.current !== userId) return
      if (error.data?.code === 'public_registration_disabled') {
        setMessage('Account registration is currently unavailable. Please contact Madaar.')
        return
      }
      if (error.data?.code === 'public_workspace_creation_disabled') {
        setMessage('Institution Workspace is currently in pilot. Contact Madaar to discuss access for your institution.')
        return
      }
      if (userId && [401, 403].includes(error.status)) {
        // A CSRF failure with a live session must not be treated as a logout.
        try { await apiFetch('auth/me/') } catch (sessionError) {
          if (sessionError.status === 401) { setExpired(true); await refreshUser() }
        }
      }
      if (error.status === 400 && error.data && !confirmedId) {
        const next = {}
        for (const key of Object.keys(error.data)) if (fieldErrors[key]) next[key] = fieldErrors[key]
        if (!user && error.data.email?.some?.(value => String(value).includes('already exists'))) next.email = 'This email is already registered. Sign in with your existing account.'
        setErrors(next)
        setMessage('Please check the highlighted fields.')
        invalidField = Object.keys(next)[0]
      } else if (error.status === 429) setMessage('Too many requests. Please wait and try again.')
      else setMessage(confirmedId ? 'Your workspace was created, but access could not be refreshed. Try opening it again.' : 'We could not complete this request. Check your connection and try again.')
    } finally {
      inFlight.current = false
      setBusy(false)
      if (invalidField) requestAnimationFrame(() => form.elements[invalidField]?.focus())
    }
  }

  if (registration && user && !busy) return <Navigate to={setupDestination} replace />
  if (entry === 'signin' && !registration) return <Navigate to="/signin" replace state={setupReturn} />
  if (entry === 'workspace') return <Navigate to={workspace.isPlatformAdmin && !workspace.currentWorkspace ? '/platform' : '/app'} replace />
  if (entry === 'checking-account' || entry === 'checking-workspace') return <PublicLocaleTree><LoadingState label={locale === 'ar' ? translatePublicText('Checking your account') : 'Checking your account'} /></PublicLocaleTree>
  if (entry === 'account-error' || entry === 'workspace-error') return <PublicLocaleTree><section className="account-access-panel">
    <h1>Account access could not be checked</h1>
    <p role="alert">We could not complete this request. Check your connection and try again.</p>
    <Button onClick={entry === 'workspace-error' ? workspace.retry : refreshUser}>Try again</Button>
    <Button as={Link} to="/" variant="outline">Back to website</Button>
  </section></PublicLocaleTree>
  return <PublicLocaleTree><div className="public-page public-setup onboarding madaar-access">
    <AuthBrand setup />
    <section className="setup-content"><div className="setup-form-wrap">
      <div className="onboarding-mobile-brand"><LogoWordmark ariaLabel={locale === 'ar' ? translatePublicText('Madaar home') : 'Madaar home'} /></div>
      {expired ? <><h2>Sign in to continue</h2><p role="alert">Your session has expired. Sign in again to set up your workspace.</p><Button as={Link} to="/signin" state={setupReturn}>Sign In</Button></> : <>
        <header className="setup-form-heading"><h1>{user ? 'Create your workspace' : 'Create your account'}</h1><p>{user ? 'You will be the administrator of this workspace.' : 'Create an account, then set up your workspace.'}</p>
          {user && <p className="onboarding-identity"><bdi>{user.email}</bdi> · <Link to="/signin">Account access</Link></p>}
        </header>
        <section className="requested-plan" aria-label="Workspace plan request">
          <div className="onboarding-plan-heading">
            <label className="form-label" htmlFor="requested-plan">Workspace plan</label>
            <Link to="/pricing">Compare workspace plans</Link>
          </div>
          <select id="requested-plan" className="form-control" value={selection.plan} disabled={busy || Boolean(createdId)} aria-invalid={selection.invalid || undefined} aria-describedby="requested-plan-help" onChange={event => changePlan(event.target.value)}><option value="">Choose a plan later</option>{workspacePlans.map(plan => <option key={plan} value={plan}>{planName(plan)}</option>)}</select>
          <small id="requested-plan-help">Complete checkout after setup. Workspace access starts after payment is verified.</small>
          {selection.invalid && <p role="alert">Choose a valid workspace plan.</p>}
        </section>
        <form className="public-form setup-form" onSubmit={submit} key={user?.id ?? 'registration'}>
          <fieldset disabled={busy || Boolean(createdId)} className="onboarding-fields">
            {!user ? <>
              <div className="onboarding-name-grid">
                <SetupField name="first_name" label="First name" errors={errors}><input {...inputProps('first_name', { autoComplete: 'given-name', maxLength: 150, required: true })} /></SetupField>
                <SetupField name="last_name" label="Last name" errors={errors}><input {...inputProps('last_name', { autoComplete: 'family-name', maxLength: 150, required: true })} /></SetupField>
              </div>
              <SetupField name="email" label="Email address" errors={errors}><input {...inputProps('email', { type: 'email', dir: 'ltr', autoComplete: 'email', maxLength: 254, required: true })} /></SetupField>
              <SetupField name="password" label="Password" errors={errors} hint="Use at least 8 characters. Avoid common passwords and personal details."><SetupPasswordInput input={inputProps('password', { autoComplete: 'new-password', maxLength: 128, required: true, hint: true })} /></SetupField>
              <SetupField name="password_confirmation" label="Confirm password" errors={errors}><SetupPasswordInput confirmation input={inputProps('password_confirmation', { autoComplete: 'new-password', maxLength: 128, required: true })} /></SetupField>
            </> : <>
              <SetupField name="name" label="Workspace name" errors={errors}><input {...inputProps('name', { maxLength: 200, required: true, autoComplete: 'organization' })} /></SetupField>
              <SetupField name="institution_type" label="Workspace type" errors={errors}><select {...inputProps('institution_type', { required: true, defaultValue: '' })}><option value="" disabled>Choose a workspace type</option>{types.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></SetupField>
              <SetupField name="email" label="Contact email (optional)" errors={errors}><input {...inputProps('email', { type: 'email', dir: 'ltr', autoComplete: 'email', maxLength: 254 })} /></SetupField>
              <SetupField name="phone" label="Phone number (optional)" errors={errors}><input {...inputProps('phone', { type: 'tel', dir: 'ltr', autoComplete: 'tel', maxLength: 32 })} /></SetupField>
              <SetupField name="timezone" label="Time zone" errors={errors}><select {...inputProps('timezone', { defaultValue: timezone, dir: 'ltr' })}>{zones.map(zone => <option key={zone} value={zone}>{zone}</option>)}</select></SetupField>
            </>}
          </fieldset>
          {message && <p className="auth-error" role="alert" aria-live="polite">{message}{message === 'Institution Workspace is currently in pilot. Contact Madaar to discuss access for your institution.' && <> <Link to="/contact?interest=institution-pilot">Request Pilot Access</Link></>}</p>}
          <Button type="submit" className="setup-submit" loading={busy}>{busy ? (user ? 'Opening your workspace…' : 'Creating your account…') : user ? createdId ? 'Open workspace' : 'Create workspace' : 'Create account'}</Button>
        </form>
      </>}
      <footer className="onboarding-footer">
        {!expired && (!user ? <p className="setup-help">Already have an account? <Link to="/signin" state={setupReturn}>Sign In</Link></p> : <p className="setup-help"><Link to="/signin">Return to account access</Link></p>)}
        <p className="setup-help"><Link to="/">Back to website</Link></p>
      </footer>
    </div></section>
  </div></PublicLocaleTree>
}
