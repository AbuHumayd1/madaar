export const GRADING_POLL_INTERVAL_MS = 5000
export const GRADING_MAX_POLLS = 24
export const isGradingPending = status => ['pending', 'processing', 'retry_pending'].includes(status)

// Existing authorized status GET only. No answer requests or automatic resubmit.
export function startGradingPolling(refresh, {
  schedule = setTimeout, cancel = clearTimeout,
} = {}) {
  let stopped = false
  let count = 0
  let timer
  async function tick() {
    if (stopped) return
    count += 1
    let pending = true
    try {
      const result = await refresh()
      pending = isGradingPending(result?.grading_status)
    } catch (error) {
      if (error?.status === 401 || error?.status === 403 || error?.status === 404) pending = false
      // A status refresh failure never changes accepted submission into failure.
    }
    if (!stopped && pending && count < GRADING_MAX_POLLS) timer = schedule(tick, GRADING_POLL_INTERVAL_MS)
  }
  timer = schedule(tick, GRADING_POLL_INTERVAL_MS)
  return () => { stopped = true; cancel(timer) }
}
