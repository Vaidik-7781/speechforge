import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'

/**
 * One audio element, with the current time kept outside React state. Only the few components
 * that subscribe re-render while playing, so a three-hour transcript stays smooth.
 */
export function usePlayer(src) {
  const audio = useRef(null)
  const subs = useRef(new Set())
  const allowed = useRef(null)
  const [playing, setPlaying] = useState(false)
  const [rate, setRateState] = useState(1)
  const [failed, setFailed] = useState(false)
  if (!audio.current) {
    audio.current = new Audio()
    audio.current.preload = 'metadata'
    audio.current.preservesPitch = true
  }

  const emit = useCallback(() => subs.current.forEach((f) => f()), [])

  useEffect(() => {
    const a = audio.current
    if (!src) return
    const at = a.currentTime, was = !a.paused
    setFailed(false)
    a.src = src
    a.playbackRate = rate
    if (at) a.currentTime = at
    if (was) a.play().catch(() => {})
  }, [src]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const a = audio.current
    let raf = 0
    const loop = () => {
      const spans = allowed.current
      if (spans && !a.paused) {           // hearing only one speaker, or skipping silence
        const t = a.currentTime
        const inside = spans.some(([s, e]) => t >= s - 0.05 && t < e)
        if (!inside) {
          const next = spans.find(([s]) => s > t)
          if (next) a.currentTime = next[0]
          else a.pause()
        }
      }
      emit()
      raf = requestAnimationFrame(loop)
    }
    const play = () => { setPlaying(true); cancelAnimationFrame(raf); loop() }
    const stop = () => { setPlaying(false); cancelAnimationFrame(raf); emit() }
    const error = () => a.src && setFailed(true)
    a.addEventListener('play', play)
    a.addEventListener('pause', stop)
    a.addEventListener('ended', stop)
    a.addEventListener('seeked', emit)
    a.addEventListener('error', error)
    return () => {
      cancelAnimationFrame(raf)
      a.pause()
      a.removeEventListener('play', play)
      a.removeEventListener('pause', stop)
      a.removeEventListener('ended', stop)
      a.removeEventListener('seeked', emit)
      a.removeEventListener('error', error)
    }
  }, [emit])

  const seek = useCallback((t, start) => {
    const a = audio.current
    a.currentTime = Math.max(0, Math.min(t, a.duration || t))
    if (start) a.play().catch(() => {})
    emit()
  }, [emit])
  const toggle = useCallback(() => {
    const a = audio.current
    if (a.paused) a.play().catch(() => setFailed(true))
    else a.pause()
  }, [])
  const setRate = useCallback((r) => { audio.current.playbackRate = r; setRateState(r) }, [])
  const only = useCallback((spans) => { allowed.current = spans }, [])
  const time = useCallback(() => audio.current.currentTime, [])
  const subscribe = useCallback((f) => { subs.current.add(f); return () => subs.current.delete(f) }, [])
  return useMemo(() => ({ playing, failed, rate, setRate, seek, toggle, time, subscribe, only }), [playing, failed, rate, setRate, seek, toggle, time, subscribe, only])
}

/** Re-render only when the derived value changes. */
export const useTime = (player, derive) => useSyncExternalStore(player.subscribe, () => derive(player.time()))

/** Index of the sentence being spoken at time t, or -1. */
export function sentenceAt(segments, t) {
  let lo = 0, hi = segments.length - 1, found = -1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (segments[mid].start <= t + 0.02) { found = mid; lo = mid + 1 } else hi = mid - 1
  }
  for (let i = found; i >= 0 && i > found - 4; i--) if (segments[i].end > t) return i
  return found >= 0 && t - segments[found].end < 0.4 ? found : -1
}
