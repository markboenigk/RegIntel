/**
 * GDPR-compliant analytics beacon.
 * No cookies, no IP storage, no fingerprinting.
 */

function getSessionId() {
  try {
    const SESSION_KEY = 'analytics_sid'
    const EXPIRY_KEY = 'analytics_sid_exp'
    const TIMEOUT_MS = 30 * 60 * 1000
    const now = Date.now()
    const existing = sessionStorage.getItem(SESSION_KEY)
    const expiry = parseInt(sessionStorage.getItem(EXPIRY_KEY) ?? '0', 10)
    if (existing && now < expiry) {
      sessionStorage.setItem(EXPIRY_KEY, String(now + TIMEOUT_MS))
      return existing
    }
    const id = crypto.randomUUID()
    sessionStorage.setItem(SESSION_KEY, id)
    sessionStorage.setItem(EXPIRY_KEY, String(now + TIMEOUT_MS))
    return id
  } catch {
    return crypto.randomUUID()
  }
}

export function trackPageVisit(pathname) {
  const endpoint = import.meta.env.VITE_TRACK_API_URL
  if (!endpoint) return

  const payload = {
    type: 'pageview',
    path: pathname,
    ref: document.referrer || '',
    title: document.title || '',
    screen: `${screen.width}x${screen.height}`,
    viewport: `${window.innerWidth}x${window.innerHeight}`,
    lang: navigator.language || '',
    sessionId: getSessionId(),
    site: import.meta.env.VITE_SITE_ID ?? '',
    t: Date.now(),
  }

  void fetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    keepalive: true,
  }).catch(() => {})
}
