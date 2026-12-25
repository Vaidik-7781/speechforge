import { ChevronDown, X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { voice } from '../lib'

export function Mark({ size = 26 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" aria-hidden="true">
      <rect x="0" y="3" width="13" height="5" rx="2.5" fill="var(--p0)" />
      <rect x="9" y="10.5" width="17" height="5" rx="2.5" fill="var(--p1)" />
      <rect x="3" y="18" width="11" height="5" rx="2.5" fill="var(--p2)" />
    </svg>
  )
}

export const Dot = ({ idx, size = 9 }) => (
  <span aria-hidden="true" className="inline-block shrink-0 rounded-full" style={{ width: size, height: size, background: voice(idx) }} />
)

export const Spinner = ({ size = 16 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" className="shrink-0 animate-spin" aria-hidden="true">
    <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeOpacity=".25" strokeWidth="3" />
    <path d="M21 12a9 9 0 0 0-9-9" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
  </svg>
)

export function Field({ label, hint, children }) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-[14px] font-[580]">{label}</label>
      {typeof children === 'function' ? children(id) : children}
      {hint && <p className="hint mt-1.5">{hint}</p>}
    </div>
  )
}

export function Select({ value, onChange, options, id, label, className = '' }) {
  return (
    <span className={`relative block ${className}`}>
      <select id={id} aria-label={label} className="field appearance-none pr-8" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <ChevronDown size={16} className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-ink-3" aria-hidden="true" />
    </span>
  )
}

export function Check({ checked, onChange, children, hint }) {
  return (
    <label className="flex items-start gap-2.5">
      <input type="checkbox" className="mt-[3px] size-4 shrink-0 accent-[var(--ink)]" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <span className="block text-[14px] leading-snug">{children}</span>
        {hint && <span className="hint block">{hint}</span>}
      </span>
    </label>
  )
}

export function Dialog({ open, onClose, title, children, wide }) {
  const ref = useRef(null)
  useEffect(() => {
    const d = ref.current
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog ref={ref} onClose={onClose} onMouseDown={(e) => e.target === ref.current && onClose()}
      className={`panel w-[calc(100vw-32px)] p-0 ${wide ? 'max-w-[640px]' : 'max-w-[440px]'}`} aria-label={title}>
      {open && (
        <div className="p-6">
          <div className="mb-4 flex items-start justify-between gap-4">
            <h2 className="text-[19px]">{title}</h2>
            <button type="button" className="btn btn-bare btn-icon -mt-1.5 -mr-2" onClick={onClose} aria-label="Close"><X size={18} /></button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  )
}

/**
 * Button with a popup list. `children` receives a function that closes it. The list is drawn in
 * the page body, because transcript blocks clip whatever hangs out of them.
 */
export function Menu({ button, label, className = 'btn btn-line', width, children }) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState(null)
  const btn = useRef(null), list = useRef(null)
  const close = useCallback(() => { setOpen(false); setPos(null) }, [])
  useLayoutEffect(() => {
    if (!open) return
    const r = btn.current.getBoundingClientRect(), m = list.current.getBoundingClientRect()
    const below = r.bottom + 6 + m.height <= window.innerHeight - 8 || r.top < m.height + 14
    setPos({ top: below ? r.bottom + 6 : r.top - m.height - 6, left: Math.max(8, Math.min(r.right - m.width, window.innerWidth - m.width - 8)) })
  }, [open])
  useEffect(() => {
    if (!open) return
    list.current.querySelector('.menu-item')?.focus({ preventScroll: true })
    const away = (e) => !list.current?.contains(e.target) && !btn.current.contains(e.target) && close()
    const y = btn.current.getBoundingClientRect().top
    const scroll = () => Math.abs((btn.current?.getBoundingClientRect().top ?? -999) - y) > 24 && close()   // the page moved away under the list
    const key = (e) => {
      if (e.key === 'Escape' || e.key === 'Tab') { close(); btn.current.focus() }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const items = [...list.current.querySelectorAll('.menu-item')]
        const i = items.indexOf(document.activeElement)
        items[(i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
        e.preventDefault()
      }
    }
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', key)
    window.addEventListener('scroll', scroll, true)
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', key)
      window.removeEventListener('scroll', scroll, true)
      window.removeEventListener('resize', close)
    }
  }, [open, close])
  return (
    <>
      <button ref={btn} type="button" className={className} aria-haspopup="menu" aria-expanded={open} aria-label={label} title={label} onClick={() => open ? close() : setOpen(true)}>{button}</button>
      {open && createPortal(<div ref={list} className="menu" style={{ width, ...(pos || { top: 0, left: 0, visibility: 'hidden' }) }}>{children(close)}</div>, document.body)}
    </>
  )
}

const ToastCtx = createContext(() => {})
export const useToast = () => useContext(ToastCtx)

export function Toasts({ children }) {
  const [list, setList] = useState([])
  const push = useCallback((text, kind = 'ok') => {
    const id = Math.random()
    setList((l) => [...l.slice(-2), { id, text, kind }])
    setTimeout(() => setList((l) => l.filter((t) => t.id !== id)), kind === 'error' ? 7000 : 3200)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-6 z-50 flex flex-col items-center gap-2 px-4" role="status" aria-live="polite">
        {list.map((t) => (
          <div key={t.id} className={`toast pointer-events-auto max-w-[520px] rounded-lg px-4 py-2.5 text-[14px] shadow-lg ${t.kind === 'error' ? 'bg-red text-white dark:text-black' : 'bg-ink text-on-ink'}`}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

export function Failure({ children, onRetry }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg bg-red-soft px-4 py-3 text-[14px]" role="alert">
      <span className="flex-1 text-ink">{children}</span>
      {onRetry && <button type="button" className="btn btn-line btn-sm" onClick={onRetry}>Try again</button>}
    </div>
  )
}

/** Who spoke when, in a thumbnail: one lane per speaker. */
export function Strip({ bins, speakers, className = '' }) {
  if (!bins?.length) return null
  const lanes = [...new Set(bins.filter((b) => b >= 0))].sort((a, b) => a - b)
  const h = 24 / Math.max(lanes.length, 2)
  const runs = []
  bins.forEach((b, i) => {
    const last = runs.at(-1)
    if (last && last.b === b) last.n += 1
    else runs.push({ b, i, n: 1 })
  })
  return (
    <svg viewBox={`0 0 ${bins.length} 24`} preserveAspectRatio="none" className={className} role="img"
      aria-label={`Speaker timeline with ${speakers.length} speakers`}>
      {runs.filter((r) => r.b >= 0).map((r) => (
        <rect key={r.i} x={r.i} width={Math.max(r.n - 0.25, 0.5)} y={lanes.indexOf(r.b) * h + h * 0.18} height={h * 0.64} fill={voice(r.b)} />
      ))}
    </svg>
  )
}
