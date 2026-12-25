import { Ear, Minus, Plus } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { clock, voice } from '../lib'
import { sentenceAt } from './player'

const AXIS = 22
const BAR = 3

/**
 * The voice score. Like a musical score, every person has a lane and time runs to the right.
 * The waveform is drawn in the lane of whoever is speaking, so who and when read at a glance.
 */
export default function VoiceScore({ rec, player, solo, onSolo }) {
  const { duration, peaks, turns, speakers, segments } = rec
  const lane = speakers.length > 6 ? 30 : speakers.length > 3 ? 38 : 48
  const height = Math.max(1, speakers.length) * lane + AXIS
  const canvas = useRef(null)
  const wrap = useRef(null)
  const [width, setWidth] = useState(600)
  const [zoom, setZoom] = useState(1)
  const view = useRef(0)
  const [hover, setHover] = useState(null)
  const dragging = useRef(false)
  const row = useMemo(() => Object.fromEntries(speakers.map((s, i) => [s.idx, i])), [speakers])
  const visible = duration / zoom
  const maxZoom = Math.max(1, Math.min(64, Math.floor(duration / 15)))

  useLayoutEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(100, Math.floor(e.contentRect.width))))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])

  const draw = useCallback(() => {
    const c = canvas.current
    if (!c) return
    const dpr = window.devicePixelRatio || 1
    if (c.width !== Math.round(width * dpr) || c.height !== Math.round(height * dpr)) {
      c.width = Math.round(width * dpr)
      c.height = Math.round(height * dpr)
    }
    const g = c.getContext('2d')
    const css = getComputedStyle(document.documentElement)
    const col = (n) => css.getPropertyValue(n).trim()
    const now = player.time()
    if (zoom > 1 && player.playing && !dragging.current) {     // follow the playhead, a page at a time
      if (now < view.current || now > view.current + visible * 0.95) view.current = now - visible * 0.08
    }
    view.current = Math.max(0, Math.min(view.current, duration - visible))
    const t0 = view.current
    const x = (t) => ((t - t0) / visible) * width
    g.setTransform(dpr, 0, 0, dpr, 0, 0)
    g.clearRect(0, 0, width, height)

    g.fillStyle = col('--line')
    speakers.forEach((_, i) => g.fillRect(0, i * lane + lane / 2 - 0.5, width, 1))

    const played = x(now)
    for (const [a, b, k] of turns) {
      if (b < t0 || a > t0 + visible || row[k] === undefined) continue
      const mid = row[k] * lane + lane / 2
      const dim = solo !== null && solo !== k
      g.fillStyle = dim ? col('--line-2') : col(voice(k).slice(4, -1))
      const from = Math.max(0, Math.floor(x(a) / BAR)), to = Math.min(Math.ceil(width / BAR), Math.max(Math.ceil(x(b) / BAR), Math.floor(x(a) / BAR) + 1))
      for (let i = from; i < to; i++) {
        const p0 = ((t0 + (i * BAR / width) * visible) / duration) * peaks.length
        const p1 = ((t0 + ((i + 1) * BAR / width) * visible) / duration) * peaks.length
        let v = 0
        for (let j = Math.floor(p0); j < Math.max(p1, Math.floor(p0) + 1) && j < peaks.length; j++) v = Math.max(v, peaks[j])
        const h = Math.max(2.5, (v / 100) ** 0.6 * (lane - 10))    // gentle curve, so quiet voices stay visible
        g.globalAlpha = i * BAR <= played ? 1 : 0.5
        g.fillRect(i * BAR, mid - h / 2, BAR - 1, h)
      }
    }
    g.globalAlpha = 1

    // time axis
    const step = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600].find((s) => (s / visible) * width > 68) || 3600
    g.font = `12px ${css.getPropertyValue('--font-sans') || 'sans-serif'}`
    g.fillStyle = col('--ink-3')
    g.textBaseline = 'bottom'
    for (let t = Math.ceil(t0 / step) * step; t <= t0 + visible; t += step) {
      const px = x(t), label = clock(t), w = g.measureText(label).width
      g.fillRect(px, height - AXIS + 2, 1, 4)
      if (px + w / 2 < width) g.fillText(label, Math.max(0, px - w / 2), height)
    }
    for (const s of segments) if (s.starred) {
      const px = x((s.start + s.end) / 2)
      if (px >= 0 && px <= width) { g.fillStyle = col('--warn'); g.beginPath(); g.arc(px, height - AXIS + 4, 3.5, 0, 7); g.fill() }
    }
    if (played >= 0 && played <= width) {
      g.fillStyle = col('--red')
      g.fillRect(Math.min(width - 2, Math.max(0, played - 1)), 0, 2, height - AXIS + 2)
    }
  }, [width, height, zoom, visible, duration, peaks, turns, speakers, segments, lane, row, solo, player])

  useEffect(() => {
    draw()
    window.addEventListener('themechange', draw)
    const off = player.subscribe(draw)
    document.fonts?.ready.then(draw)
    return () => { off(); window.removeEventListener('themechange', draw) }
  }, [draw, player])

  const timeAt = (e) => {
    const r = canvas.current.getBoundingClientRect()
    return Math.max(0, Math.min(duration, view.current + ((e.clientX - r.left) / r.width) * visible))
  }
  const point = (e) => {
    const r = canvas.current.getBoundingClientRect(), t = timeAt(e)
    const i = sentenceAt(segments, t)
    setHover({ x: e.clientX - r.left, t, seg: i >= 0 ? segments[i] : null })
    if (dragging.current) player.seek(t)
  }
  const changeZoom = (z) => {
    z = Math.max(1, Math.min(maxZoom, z))
    const now = player.time(), inView = now >= view.current && now <= view.current + visible
    const anchor = inView ? now : view.current + visible / 2
    view.current = anchor - (anchor - view.current) * (zoom / z)
    setZoom(z)
  }
  useEffect(() => {
    const c = canvas.current
    const wheel = (e) => {
      if (zoom === 1 || (Math.abs(e.deltaX) < Math.abs(e.deltaY) && !e.shiftKey)) return
      e.preventDefault()
      view.current += ((e.deltaX || e.deltaY) / width) * visible
      draw()
    }
    c.addEventListener('wheel', wheel, { passive: false })
    return () => c.removeEventListener('wheel', wheel)
  }, [zoom, width, visible, draw])

  const speakerOf = (seg) => speakers.find((s) => s.id === seg.speaker_id)
  return (
    <div className="flex gap-3">
      <div className="w-[92px] shrink-0 sm:w-[150px]">
        {speakers.map((s) => (
          <div key={s.id} className="group flex items-center gap-2" style={{ height: lane }}>
            <span className="h-[60%] w-1 shrink-0 rounded-full" style={{ background: voice(s.idx) }} />
            <span className="min-w-0 flex-1 truncate text-[14px] font-[580]" title={s.name}>{s.name}</span>
            <button type="button" aria-pressed={solo === s.idx} onClick={() => onSolo(solo === s.idx ? null : s.idx)}
              title={solo === s.idx ? 'Hear everyone' : `Hear only ${s.name}`} aria-label={solo === s.idx ? 'Hear everyone' : `Hear only ${s.name}`}
              className={`btn btn-icon btn-sm ${solo === s.idx ? 'btn-main' : 'btn-bare'}`}><Ear size={15} /></button>
          </div>
        ))}
        {maxZoom > 1 && (
          <div className="flex items-center gap-1" style={{ height: AXIS }}>
            <button type="button" className="btn btn-bare !min-h-[22px] !w-6 !p-0" onClick={() => changeZoom(zoom / 2)} disabled={zoom === 1} aria-label="Zoom out"><Minus size={14} /></button>
            <span className="hint num hidden sm:inline">{zoom}×</span>
            <button type="button" className="btn btn-bare !min-h-[22px] !w-6 !p-0" onClick={() => changeZoom(zoom * 2)} disabled={zoom >= maxZoom} aria-label="Zoom in"><Plus size={14} /></button>
          </div>
        )}
      </div>
      <div ref={wrap} className="relative min-w-0 flex-1">
        <canvas ref={canvas} className="block w-full cursor-crosshair touch-pan-y" style={{ height }} role="slider" tabIndex={0}
          aria-label="Position in the recording" aria-valuemin={0} aria-valuemax={Math.round(duration)} aria-valuenow={Math.round(player.time())} aria-valuetext={clock(player.time())}
          onPointerDown={(e) => { dragging.current = true; e.currentTarget.setPointerCapture(e.pointerId); player.seek(timeAt(e)) }}
          onPointerMove={point} onPointerUp={() => { dragging.current = false }} onPointerCancel={() => { dragging.current = false }} onPointerLeave={() => setHover(null)} />
        {hover && (
          <>
            <span className="pointer-events-none absolute top-0 w-px bg-ink-3" style={{ left: hover.x, height: height - AXIS }} />
            <div className="pointer-events-none absolute z-30 w-max max-w-[300px] rounded-lg border border-line-2 bg-surface px-3 py-2 text-[13px] shadow-lg"
              style={{ top: height + 4, left: Math.max(0, Math.min(hover.x - 150, width - 300)) }}>
              <span className="num font-[620]">{clock(hover.t)}</span>
              {hover.seg && speakerOf(hover.seg) && <span className="ml-2 inline-flex items-center gap-1.5 text-ink-2"><span className="h-3 w-1 rounded-full" style={{ background: voice(speakerOf(hover.seg).idx) }} />{speakerOf(hover.seg).name}</span>}
              {hover.seg && <span className="mt-1 line-clamp-2 block font-speech text-[14px] leading-snug">{hover.seg.text}</span>}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
