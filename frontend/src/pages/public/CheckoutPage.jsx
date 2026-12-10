import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import LogoWordmark from '../../components/common/LogoWordmark.jsx'
import ThemeSwitch from '../../components/common/ThemeSwitch.jsx'
import { useWorkspace } from '../../context/WorkspaceContext.jsx'
import { PublicLanguageSwitcher, usePublicLocale } from '../../context/PublicLocaleContext.jsx'
import { apiFetch } from '../../services/api.js'
import { billingRequest, checkoutState, paymentReturnReference, safePaymentUrl } from '../../services/subscriptions.js'
import { planName, workspacePlans } from '../../utils/requestedPlan.js'
import './checkout.css'

export function CheckoutSummary({ data, busy, message, returning, onPlan, onPay, onVerify, onSimulate, onEnter, onReload, t = text => text }) {
  const state = checkoutState(data)
  const plan = planName(data?.selected_plan)
  const active = state === 'active'
  const currentStep = active ? 4 : 3
  const statusCopy = {
    active: ['Subscription active', 'الاشتراك نشط'],
    past_due: ['Renewal payment needs attention. Contact Madaar to restore access.', 'دفع التجديد يحتاج إلى متابعة. تواصل مع مدار لاستعادة الوصول.'],
    expired: ['Your subscription period has ended. Contact Madaar to renew.', 'انتهت فترة الاشتراك. تواصل مع مدار للتجديد.'],
    pending: ['Payment pending — verification is required', 'الدفع معلّق — يلزم التحقق'],
    failed: ['Payment failed. No subscription was activated.', 'فشل الدفع. لم يُفعّل أي اشتراك.'],
    cancelled: ['Payment or subscription cancelled.', 'أُلغي الدفع أو الاشتراك.'],
    review: ['Review your plan, then continue to checkout.', 'راجع خطتك ثم تابع إلى الدفع.'],
  }
  const journey = [
    { label: t('Account', 'الحساب'), complete: true },
    { label: t('Institution', 'المؤسسة'), complete: true },
    { label: t('Subscription', 'الاشتراك'), complete: active },
    { label: t('Workspace', 'مساحة العمل'), complete: false },
  ]

  return <div className="checkout-layout" aria-busy={busy}>
    <section className="checkout-primary">
      <div className="checkout-primary__identity">
        <LogoWordmark to="/workspace" ariaLabel={t('Madaar workspace', 'مساحة عمل مدار')} />
        <span>{t('Institution activation', 'تفعيل المؤسسة')}</span>
      </div>
      <div className="checkout-intro">
        <p className="checkout-eyebrow">{t('INSTITUTION ACTIVATION · STEP 03', 'تفعيل المؤسسة · الخطوة 03')}</p>
        <h1>{active ? t('Your workspace is ready.', 'مساحة عملك جاهزة.') : t('Your institution is ready for its next step.', 'مؤسستك جاهزة للخطوة التالية.')}</h1>
        <p className="checkout-intro__copy">{active
          ? t('Your subscription is active. Continue into your Madaar workspace.', 'اشتراكك نشط. تابع إلى مساحة عملك في مدار.')
          : t('One deliberate step remains before you enter your Madaar workspace.', 'تبقّت خطوة واحدة قبل دخول مساحة عملك في مدار.')}</p>
      </div>

      <nav className="activation-journey" aria-label={t('Workspace activation progress', 'تقدم تفعيل مساحة العمل')}>
        <ol>{journey.map(({ label, complete }, index) => <li key={label} className={index + 1 === currentStep ? 'is-current' : complete ? 'is-complete' : ''} aria-current={index + 1 === currentStep ? 'step' : undefined}>
          <span className="activation-journey__marker" aria-hidden="true">{complete ? '✓' : String(index + 1).padStart(2, '0')}</span><span>{label}</span>
        </li>)}</ol>
      </nav>

      <section className="checkout-institution" aria-label={t('Institution', 'المؤسسة')}>
        <span className="checkout-institution__monogram" aria-hidden="true">{data?.institution?.name?.trim()?.charAt(0)?.toUpperCase() || 'M'}</span>
        <div><span className="checkout-meta-label">{t('YOUR INSTITUTION', 'مؤسستك')}</span>
          <h2>{data?.institution?.name ? <bdi>{data.institution.name}</bdi> : t('Confirming institution…', 'جارٍ تأكيد المؤسسة…')}</h2>
          <p>{t('Institution workspace', 'مساحة عمل المؤسسة')} <span aria-hidden="true">·</span> {data?.institution?.id ? `ID ${data.institution.id}` : t('Secure account', 'حساب آمن')}</p>
        </div>
      </section>

      <section className={`checkout-status checkout-status--${state}`} role={message ? 'alert' : 'status'}>
        <span className="checkout-status__icon" aria-hidden="true">{state === 'active' ? '✓' : state === 'failed' ? '!' : '↗'}</span>
        <div>
          <span className="checkout-meta-label">{t(active ? 'ACCESS STATUS' : 'NEXT STEP', active ? 'حالة الوصول' : 'الخطوة التالية')}</span>
          <strong>{data ? t(...statusCopy[state]) : t('Confirming your subscription details', 'جارٍ تأكيد تفاصيل اشتراكك')}</strong>
          {message && <p>{message}</p>}
          {!active && data && !data.checkout_available && <p>{t('Your selected plan is saved. Commercial checkout is not currently configured for this plan. Contact Madaar for an assisted path.', 'تم حفظ خطتك المختارة. الدفع التجاري غير مهيأ حاليًا لهذه الخطة. تواصل مع مدار للمساعدة.')}</p>}
          {busy && returning && <p>{t('Verifying payment securely…', 'جارٍ التحقق الآمن من الدفع…')}</p>}
          {data?.simulated && <p>{t('Simulated test subscription — no payment collected.', 'اشتراك تجريبي محاكى — لم يُحصّل أي مبلغ.')}</p>}
        </div>
        {!data && message && <button type="button" className="checkout-secondary-button" disabled={busy} onClick={onReload}>{t('Try again', 'حاول مجددًا')}</button>}
      </section>

      {data && <div className="checkout-primary__actions">
        {active ? <><button className="checkout-primary-button" disabled={busy} onClick={onEnter}>{t('Enter workspace', 'ادخل مساحة العمل')}<span aria-hidden="true">→</span></button>
          <p>{t('For plan changes or cancellation assistance, contact Madaar. Proration and effective dates are not yet defined.', 'لتغيير الخطة أو المساعدة في الإلغاء، تواصل مع مدار. لم تُحدد بعد قواعد احتساب الفروق ومواعيد سريان التغييرات.')}</p></>
          : <>
            {data.checkout_available && <button className="checkout-primary-button" disabled={busy} onClick={onPay}>{t(state === 'pending' ? 'Resume payment' : 'Continue to payment', state === 'pending' ? 'استأنف الدفع' : 'تابع إلى الدفع')}<span aria-hidden="true">→</span></button>}
            {data.reference && <button className="checkout-secondary-button" disabled={busy} onClick={onVerify}>{t('Check payment status', 'تحقق من حالة الدفع')}</button>}
            {!data.checkout_available && <Link className="checkout-primary-button checkout-assisted-button" to="/contact">{t('Ask Madaar about activation', 'استفسر من مدار عن التفعيل')}<span aria-hidden="true">→</span></Link>}
            {!data.checkout_available && <p className="checkout-action-note">{t('Checkout pricing is not yet available for this plan. Contact Madaar for availability.', 'أسعار الدفع لهذه الخطة غير متاحة بعد. تواصل مع مدار للاستفسار عن الإتاحة.')}</p>}
          </>}
        <div className="checkout-links"><Link to="/pricing">{t('Compare plans', 'قارن الخطط')}</Link>{(active || data.checkout_available) && <Link to="/contact">{t('Contact Madaar', 'تواصل مع مدار')}</Link>}</div>
      </div>}
    </section>

    <aside className="checkout-summary" aria-label={t('Subscription summary', 'ملخص الاشتراك')}>
      <div className="checkout-summary__top"><span className="checkout-meta-label">{t('SUBSCRIPTION SUMMARY', 'ملخص الاشتراك')}</span><span className="checkout-summary__seal" aria-hidden="true">M</span></div>
      <div className="checkout-plan">
        <span className="checkout-plan__overline">{t('SELECTED PLAN', 'الخطة المختارة')}</span>
        <h2>{plan || planName(data?.active_plan) || t('Choose a plan', 'اختر خطة')}</h2>
        <span className="checkout-plan__selected">{t('Selected', 'محدد')} <span aria-hidden="true">✓</span></span>
      </div>
      {data?.active_plan && <p className="checkout-summary__row"><span>{t('Active plan', 'الخطة النشطة')}</span><strong>{planName(data.active_plan)}</strong></p>}
      {data?.current_period_end && <p className="checkout-summary__row"><span>{t('Current period ends', 'تنتهي الفترة الحالية')}</span><strong><time dateTime={data.current_period_end}>{new Date(data.current_period_end).toLocaleDateString()}</time></strong></p>}
      <div className="checkout-summary__billing">
        <span className="checkout-meta-label">{t('BILLING CONFIGURATION', 'إعدادات الفوترة')}</span>
        {data?.billing
          ? <strong>{data.billing.currency} {(data.billing.amount / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })} <small>· {data.billing.interval}</small></strong>
          : <p>{t('Not configured yet', 'غير مهيأ بعد')}</p>}
      </div>
      {!data?.active_plan && data && state !== 'pending' && <label className="checkout-plan-select">{t('Review or change plan', 'راجع الخطة أو غيّرها')}
        <select value={data.selected_plan || ''} disabled={busy} onChange={event => onPlan(event.target.value)}><option value="">{t('Choose a plan', 'اختر خطة')}</option>{workspacePlans.map(item => <option key={item} value={item}>{planName(item)}</option>)}</select>
      </label>}
      <p className="checkout-summary__note">{t('Plan selection is saved to your institution. Access follows confirmed entitlement, not the requested plan.', 'يُحفظ اختيار الخطة للمؤسسة. ويعتمد الوصول على الاستحقاق المؤكد، لا على الخطة المطلوبة.')}</p>

      {data?.test_bypass_available === true && <section className="checkout-dev-panel">
        <span>{t('LOCAL TEST · DEVELOPMENT', 'اختبار محلي · للتطوير')}</span>
        <p>{t('Test-only activation. No customer payment is collected.', 'تفعيل للاختبار فقط. لا يتم تحصيل أي دفعة من العميل.')}</p>
        <button type="button" disabled={busy} onClick={onSimulate}>{t('Activate test subscription', 'فعّل اشتراكًا تجريبيًا')}</button>
      </section>}
    </aside>
  </div>
}

export default function CheckoutPage({ returning = false }) {
  const [search] = useSearchParams()
  const { locale, direction } = usePublicLocale()
  const t = (en, ar) => locale === 'ar' ? ar : en
  const workspace = useWorkspace()
  const institution = search.get('institution') || workspace.currentWorkspace?.institution.id
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const version = useRef(0)
  const inFlight = useRef(false)
  async function operate(action = '', body) {
    if (inFlight.current) return
    inFlight.current = true
    const current = version.current
    setBusy(true); setMessage('')
    try {
      const result = await billingRequest(apiFetch, institution, action, body)
      if (current !== version.current) return
      if (action === 'initialize') {
        const url = safePaymentUrl(result.authorization_url)
        if (!url) throw new Error('Invalid payment destination')
        window.location.assign(url)
      } else setData(result)
    } catch (error) {
      if (current === version.current) setMessage(t(error.status === 503 ? 'Checkout is currently unavailable. Please contact Madaar.' : 'We could not confirm this request. Retry or contact Madaar.', error.status === 503 ? 'الدفع غير متاح حاليًا. تواصل مع مدار.' : 'تعذر تأكيد الطلب. أعد المحاولة أو تواصل مع مدار.'))
    } finally { inFlight.current = false; if (current === version.current) setBusy(false) }
  }
  useEffect(() => {
    const current = ++version.current
    setData(null); setMessage('')
    if (!institution || !/^\d+$/.test(String(institution))) { setMessage(t('Select an institution to continue.', 'اختر مؤسسة للمتابعة.')); return }
    let cancelled = false
    setBusy(true)
    billingRequest(apiFetch, institution).then(async result => {
      if (cancelled) return
      setData(result)
      const reference = returning ? paymentReturnReference(search.toString()) : null
      if (returning && !reference) setMessage(t('No valid payment reference was returned. Check your payment status below.', 'لم يُرجع مرجع دفع صالح. تحقق من حالة الدفع أدناه.'))
      if (reference) {
        const verified = await billingRequest(apiFetch, institution, 'verify', { reference })
        if (!cancelled) setData(verified)
      }
    }).catch(() => { if (!cancelled) setMessage(t('Payment status could not be confirmed. Retry or contact Madaar.', 'تعذر تأكيد حالة الدفع. أعد المحاولة أو تواصل مع مدار.')) }).finally(() => { if (!cancelled) setBusy(false) })
    return () => { cancelled = true; if (version.current === current) version.current++ }
  }, [institution, returning, search.toString()])
  return <div className="checkout-experience" lang={locale} dir={direction}>
    <div className="checkout-utilities" aria-label={t('Display preferences', 'تفضيلات العرض')}>
      <ThemeSwitch locale={locale} />
      <PublicLanguageSwitcher compact />
    </div>
    <main className="checkout-page">
      <CheckoutSummary {...{ data, busy, message, returning, t }} onReload={() => window.location.reload()} onPlan={plan => operate('', { plan })} onPay={() => operate('initialize', {})} onVerify={() => operate('verify', { reference: data.reference })} onSimulate={() => operate('test-activate', {})} onEnter={async () => { try { await workspace.refreshAndSelect(data.institution.id); window.location.assign('/app') } catch { setMessage(t('Workspace access could not be refreshed. Please retry.', 'تعذر تحديث وصول مساحة العمل. أعد المحاولة.')) } }} />
    </main>
  </div>
}
