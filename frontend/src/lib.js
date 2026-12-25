export const voice = (idx) => `var(--p${((idx % 8) + 8) % 8})`

export function clock(t) {
  t = Math.max(0, Math.floor(t || 0))
  const h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, s = String(t % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}

export function span(sec) {
  sec = Math.round(sec || 0)
  if (sec < 60) return `${sec} sec`
  const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60)
  return h ? `${h} h${m ? ` ${m} min` : ''}` : `${Math.floor(sec / 60)} min${sec < 600 && sec % 60 ? ` ${sec % 60} sec` : ''}`
}

export function when(iso) {
  const d = new Date(iso), diff = (Date.now() - d) / 1000
  if (diff < 60) return 'Just now'
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`
  if (new Date().toDateString() === d.toDateString()) return `Today, ${d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
  return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' })
}

export const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`
export const pct = (x, d = 0) => `${(x * 100).toFixed(d)}%`

export function applyTheme(theme) {
  try { localStorage.setItem('theme', theme) } catch { /* storage may be blocked */ }
  const dark = theme === 'dark' || (theme === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  window.dispatchEvent(new Event('themechange'))
}

export const MODELS = [
  { value: 'tiny', label: 'Tiny: fastest' },
  { value: 'base', label: 'Base: fast' },
  { value: 'small', label: 'Small: balanced' },
  { value: 'turbo', label: 'Large v3 turbo: most accurate' },
]

export const TONES = ['neutral', 'happy', 'surprised', 'sad', 'angry', 'fearful', 'disgusted']
