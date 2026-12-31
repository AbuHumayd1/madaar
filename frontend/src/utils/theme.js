export const THEME_KEY = 'madaar.theme'
export function savedTheme(storage) {
  try { const value = (storage === undefined ? globalThis.localStorage : storage)?.getItem(THEME_KEY); return ['light', 'dark'].includes(value) ? value : null } catch { return null }
}
export function initialTheme(environment = globalThis) {
  try {
    if (environment.location?.pathname === '/take-exam/portal') {
      const supplied = new URLSearchParams(environment.location.search).get('theme')
      if (['light', 'dark'].includes(supplied)) return supplied
    }
    if (environment.location?.pathname.startsWith('/take-exam/') && environment.sessionStorage?.getItem('portalReturn') === 'dic') {
      const tabTheme = environment.sessionStorage.getItem('madaar.portalTheme')
      if (['light', 'dark'].includes(tabTheme)) return tabTheme
    }
  } catch { /* Storage access can be disabled. */ }
  let preference
  try { preference = savedTheme(environment.localStorage) } catch { /* Storage access can be disabled. */ }
  return preference || 'light'
}
export function applyTheme(theme, environment = globalThis, persist = false) {
  if (!['light', 'dark'].includes(theme)) return
  if (environment.document) {
    environment.document.documentElement.dataset.theme = theme
    environment.document.documentElement.style.colorScheme = theme
  }
  if (persist) { try { environment.localStorage?.setItem(THEME_KEY, theme) } catch { /* In-memory choice still works. */ } }
}
