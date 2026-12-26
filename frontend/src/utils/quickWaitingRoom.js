// Counts down to the server's opening time, then asks the server again.
// The browser never decides that an exam is open.
const JITTER_MS = 5000       // spreads candidates who were all waiting for the same instant
const RESYNC_MS = 300000     // notices a rescheduled exam without constant polling
const RESYNC_SPREAD_MS = 30000
const RETRY_MS = 5000

export function createWaitingRoom({ seconds, sync, onTick, now = () => performance.now(),
  schedule = (run, ms) => setTimeout(run, ms), cancel = id => clearTimeout(id), random = Math.random }) {
  const opensAt = now() + seconds * 1000
  let checkAt = Math.min(opensAt + random() * JITTER_MS, now() + RESYNC_MS + random() * RESYNC_SPREAD_MS)
  let timer = null
  let checking = false
  let disposed = false

  async function check() {
    if (checking || disposed) return
    checking = true
    const answered = await sync().catch(() => false)
    checking = false
    // An answer replaces the session, and the page then starts a new countdown.
    // Until then, or after a failure, wait before asking again.
    if (!disposed) checkAt = now() + RETRY_MS + random() * (answered ? 0 : JITTER_MS)
  }

  function tick() {
    if (disposed) return
    onTick(Math.max(0, Math.ceil((opensAt - now()) / 1000)))
    if (now() >= checkAt) check()
    timer = schedule(tick, 1000)
  }

  tick()
  return { check, dispose() { disposed = true; cancel(timer) } }
}

export function formatCountdown(seconds) {
  const days = Math.floor(seconds / 86400)
  const clock = [Math.floor(seconds / 3600) % 24, Math.floor(seconds / 60) % 60, seconds % 60]
    .map(value => String(value).padStart(2, '0')).join(':')
  return days ? `${days}d ${clock}` : clock
}
