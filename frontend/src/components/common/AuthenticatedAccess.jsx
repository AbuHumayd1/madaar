import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { apiFetch } from '../../services/api.js'
import { candidateAccess } from '../../services/session.js'
import { onboardingDestination } from '../../services/onboarding.js'
import { signInDestination, preferredPortalDestination } from '../../utils/signInDestination.js'
import Button from './Button.jsx'
import LoadingState from './LoadingState.jsx'
import LanguageModeControl from './LanguageModeControl.jsx'
import { SignOutButton } from './AccountMenu.jsx'

// Keep the effect callable in regression tests: server rendering never executes useEffect.
export function startCandidateAccessCheck({ user, platformOnly, refreshUser, setCandidate, checkCandidateAccess = candidateAccess }) {
  let cancelled = false
  const controller = new AbortController()
  setCandidate(null)
  const accessRequest = platformOnly ? Promise.resolve(false) : checkCandidateAccess(apiFetch, user, { signal: controller.signal })
  accessRequest.then(available => {
    if (!cancelled) setCandidate({ userId: user.id, available })
  }).catch(error => {
    if (cancelled) return
    if (error.status === 401) refreshUser()
    else setCandidate({ userId: user.id, error: true })
  })
  return () => { cancelled = true; controller.abort() }
}

export default function AuthenticatedAccess({ preferredPortal = null, platformOnly = false }) {
  const { user, refreshUser } = useAuth()
  const workspace = useWorkspace()
  const { label: t, direction } = useLanguageMode()
  const location = useLocation()
  const navigate = useNavigate()
  const [candidate, setCandidate] = useState(null)
  const [retryKey, setRetryKey] = useState(0)
  useEffect(() => startCandidateAccessCheck({ user, platformOnly, refreshUser, setCandidate }), [user.id, user.is_candidate, refreshUser, retryKey, platformOnly])
  const resolved = candidate?.userId === user.id
  const loading = workspace.loading || !resolved
  const error = workspace.error || candidate?.error
  const hasWorkspace = !loading && (workspace.workspaces.length > 0 || workspace.isPlatformAdmin)
  const hasCandidate = !loading && candidate.available
  const requestedDestination = preferredPortalDestination(preferredPortal, hasWorkspace, hasCandidate, workspace.isPlatformAdmin)
  const destination = !loading && !error ? (platformOnly ? (workspace.isPlatformAdmin ? '/platform' : null) : requestedDestination || signInDestination(user, workspace.workspaces, location.state?.from, hasCandidate, workspace.currentRole, workspace.isPlatformAdmin)) : null
  useEffect(() => { if (destination) navigate(destination, { replace: true }) }, [destination, navigate])
  const retry = () => { setCandidate(null); setRetryKey(value => value + 1); workspace.retry() }
  return <section className="account-access-panel" dir={direction}>
    <LanguageModeControl />
    {loading || destination ? <LoadingState label={t('Checking your account access', 'جار التحقق من صلاحيات حسابك')} /> : error ? <>
      <h1>{t('Account access could not be checked', 'تعذر التحقق من صلاحيات الحساب')}</h1>
      <p role="alert">{t('We could not verify your application access. Check your connection and try again. If your sign-in has expired, you will be asked to sign in again.', 'تعذر التحقق من صلاحية دخولك. تحقق من اتصالك وحاول مجددًا. إذا انتهت جلستك، سيُطلب منك تسجيل الدخول مرة أخرى.')}</p>
      <div className="account-access-actions"><Button onClick={retry}>{t('Try again', 'إعادة المحاولة')}</Button></div>
    </> : platformOnly ? <>
      <h1>{t('Administrator access required', 'يلزم صلاحية مدير المنصة')}</h1>
      <p role="alert">{t('This account is not authorized to administer Madaar. Sign out to use an authorized administrator account.', 'هذا الحساب غير مصرح له بإدارة مدار. سجّل الخروج لاستخدام حساب مدير مصرح له.')}</p>
      <div className="account-access-actions"><Button as={Link} to="/signin" variant="outline">{t('Return to account sign-in', 'العودة إلى تسجيل دخول الحساب')}</Button></div>
    </> : hasWorkspace && hasCandidate ? <>
      <h1>{t('Where would you like to continue?', 'أين تود المتابعة؟')}</h1>
      <p>{t('Your account can access a workspace and the Student Portal.', 'يمكن لحسابك الوصول إلى مساحة عمل وبوابة الطلاب.')}</p>
      <div className="account-access-actions"><Button as={Link} to={workspace.isPlatformAdmin ? '/platform' : '/app'} replace>{t(workspace.isPlatformAdmin ? 'Continue to platform' : 'Continue to workspace', workspace.isPlatformAdmin ? 'المتابعة إلى المنصة' : 'المتابعة إلى مساحة العمل')}</Button><Button as={Link} to="/student" replace variant="outline">{t('Continue to Student Portal', 'المتابعة إلى بوابة الطلاب')}</Button></div>
    </> : <>
      <h1>{t('No application access yet', 'لا تتوفر صلاحية دخول إلى التطبيق حاليا')}</h1>
      <p>{t('Your account is signed in, but no active workspace or candidate access is available. Contact your organizer if you expected access.', 'تم تسجيل دخولك، لكن لا تتوفر صلاحية نشطة لمساحة عمل أو بوابة الطلاب. تواصل مع الجهة المنظمة إذا كنت تتوقع صلاحية دخول.')}</p>
      <div className="account-access-actions"><Button as={Link} to={onboardingDestination}>{t('Set up workspace', 'إعداد مساحة عمل')}</Button><Button onClick={retry} variant="outline">{t('Check access again', 'التحقق من الصلاحيات مجددا')}</Button><Button as={Link} to="/" variant="outline">{t('Return to website', 'العودة إلى الموقع')}</Button></div>
    </>}
    {!loading && !destination && <SignOutButton />}
  </section>
}
