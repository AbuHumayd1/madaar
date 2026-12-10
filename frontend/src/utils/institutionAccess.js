export function institutionCapability(institution, capability) {
  const decision = institution?.access?.capabilities?.[capability]
  return { allowed: decision?.allowed === true, reason: decision?.reason || 'not_configured' }
}
export function planLabel(access, t = text => text) {
  if (access?.managed_service) return t('Managed Examination', 'الاختبارات المُدارة')
  return { starter: 'Starter', growth: 'Growth', professional: 'Professional', enterprise: 'Enterprise' }[access?.plan]
    || t(access?.state === 'pending' ? 'Complete checkout' : 'Plan awaiting configuration', access?.state === 'pending' ? 'أكمل الدفع' : 'الخطة بانتظار الإعداد')
}
