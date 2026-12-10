const root = 'workspace-billing/subscription/'
export const subscriptionPath = institutionId => `/checkout?institution=${encodeURIComponent(institutionId)}`
export function billingRequest(request, institutionId, action = '', body) {
  return request(`${root}${action ? `${action}/` : ''}?institution=${encodeURIComponent(institutionId)}`, body === undefined ? {} : { method: action ? 'POST' : 'PATCH', body })
}
export function paymentReturnReference(search) {
  const values = new URLSearchParams(search).getAll('reference')
  return values.length === 1 && /^[A-Za-z0-9_.:-]{1,100}$/.test(values[0]) ? values[0] : null
}
export function checkoutState(data) {
  if (!data) return 'loading'
  if (data.status === 'active') return 'active'
  if (data.status === 'past_due') return 'past_due'
  if (data.status === 'expired') return 'expired'
  if (data.payment_status === 'failed') return 'failed'
  if (data.payment_status === 'cancelled' || data.status === 'cancelled') return 'cancelled'
  if (data.status === 'payment_pending') return 'pending'
  return 'review'
}
export function safePaymentUrl(value) {
  try { const url = new URL(value); return url.protocol === 'https:' && url.hostname === 'checkout.paystack.com' && !url.username && !url.password ? url.href : null } catch { return null }
}
