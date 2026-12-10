import { Link } from 'react-router-dom'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { useLanguageMode } from '../../context/LanguageModeContext.jsx'
import { planLabel } from '../../utils/institutionAccess.js'
import './institution-access.css'
import { planName } from '../../utils/requestedPlan.js'
import { subscriptionPath } from '../../services/subscriptions.js'

export function PlanDetails({ access, institutionId, canManage = false, t = text => text }) {
  if (!access) return null
  const stateLabel = { pending: ['Complete checkout', 'أكمل الدفع'], active: ['Active', 'نشط'], suspended: ['Access suspended', 'الوصول معلّق'], legacy: ['Existing access', 'الوصول الحالي'] }[access.state]
  return <section className="ic-profile institution-plan" data-access-state={access.state}><div className="institution-plan__heading"><h2>{t('Institution access', 'وصول المؤسسة')}</h2>{stateLabel && !access.managed_service && <span className="access-pill">{t(...stateLabel)}</span>}</div><p><strong>{planLabel(access, t)}</strong></p>
    {access.state === 'legacy' && !access.managed_service && <p>{t('Your existing access is preserved while your plan is configured.', 'وصولك الحالي محفوظ إلى حين إعداد خطتك.')}</p>}
    {access.state === 'pending' && planName(access.requested_plan) && <p>{t('Requested plan', 'الخطة المطلوبة')}: <strong>{planName(access.requested_plan)}</strong></p>}
    {!access.managed_service && <ul className="institution-plan__capabilities">{[['institution_core', 'Institutional and assessment tools', 'أدوات المؤسسة والتقييم'], ['student_portal_provisioning', 'New student portal accounts', 'حسابات بوابة الطلاب الجديدة']].map(([key, en, ar]) => <li key={key} data-available={access.capabilities?.[key]?.allowed === true}><span>{t(en, ar)}</span><strong className="access-pill">{access.capabilities?.[key]?.allowed ? t('Available', 'متاح') : t('Not available with current access', 'غير متاح ضمن الوصول الحالي')}</strong></li>)}</ul>}
    {access.subscription && <><p>{t('Subscription status', 'حالة الاشتراك')}: <strong>{access.subscription.status}</strong></p>{access.subscription.current_period_end && <p>{t('Current period ends', 'تنتهي الفترة الحالية')}: <time dateTime={access.subscription.current_period_end}>{new Date(access.subscription.current_period_end).toLocaleDateString()}</time></p>}{access.subscription.simulated && <p>{t('Simulated test subscription', 'اشتراك تجريبي محاكى')}</p>}</>}
    {!access.managed_service && canManage && institutionId && <Link className="workspace-action" to={subscriptionPath(institutionId)}>{t(access.subscription?.status === 'active' ? 'Manage subscription' : 'Continue checkout', access.subscription?.status === 'active' ? 'إدارة الاشتراك' : 'تابع الدفع')}</Link>}
  </section>
}
export default function InstitutionAccessGate({ children }) {
  const { currentWorkspace, currentRole, retry } = useWorkspace()
  const { label: t } = useLanguageMode()
  const access = currentWorkspace?.institution?.access
  if (!access || access.managed_service || access.capabilities?.institution_core?.allowed) return children
  return <section className="ic-page access-gate"><h1>{t(access.state === 'pending' ? 'Complete your workspace activation' : 'Institution access is unavailable', access.state === 'pending' ? 'أكمل تفعيل مساحة عملك' : 'وصول المؤسسة غير متاح')}</h1>
    <p>{t('Your account and institution setup are saved. Complete checkout to activate your selected plan after payment verification. For custom arrangements, contact Madaar.', 'تم حفظ حسابك وإعداد مؤسستك. أكمل الدفع لتفعيل خطتك بعد التحقق منه. للترتيبات المخصصة، تواصل مع مدار.')}</p>
    <PlanDetails access={access} institutionId={currentWorkspace.institution.id} canManage={['institution_admin', 'platform_admin'].includes(currentRole)} t={t} /><div className="access-gate__actions"><button className="workspace-action" onClick={retry}>{t('Check access again', 'التحقق من الوصول مجددًا')}</button> <Link className="workspace-action" to="/contact">{t('Contact Madaar', 'تواصل مع مدار')}</Link></div>
  </section>
}
