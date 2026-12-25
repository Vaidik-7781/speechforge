import { Mic, Pause, RotateCcw, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { clock } from '../lib'
import { Failure } from './ui'

const TYPES = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus']

/** Microphone take with a live level meter. Calls onTake(File|null) when a take is ready or discarded. */
export default function Recorder({ onTake, name = 'Recording' }) {
  const [state, setState] = useState('idle')        // idle | live | paused | ready
  const [seconds, setSeconds] = useState(0)
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [quiet, setQuiet] = useState(false)
  const rec = useRef(null), stream = useRef(null), ctx = useRef(null), meter = useRef(null), clockRef = useRef({ base: 0, at: 0 })

  const release = () => {
    stream.current?.getTracks().forEach((t) => t.stop())
    ctx.current?.close().catch(() => {})
    stream.current = ctx.current = null
  }
  useEffect(() => () => { if (rec.current?.state !== 'inactive') { rec.current && (rec.current.onstop = null); rec.current?.stop() } release() }, [])
  useEffect(() => () => { url && URL.revokeObjectURL(url) }, [url])

  const start = async () => {
    setError('')
    if (!navigator.mediaDevices?.getUserMedia) {
      setError('This browser only allows recording on a secure page. Open SpeechForge at http://localhost or over https.')
      return
    }
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true } })
    } catch (e) {
      setError(e.name === 'NotFoundError' ? 'No microphone was found.' : 'The microphone is blocked. Allow it in the browser’s site settings, then try again.')
      return
    }
    const type = TYPES.find((t) => MediaRecorder.isTypeSupported(t))
    const chunks = []
    const r = new MediaRecorder(stream.current, type ? { mimeType: type, audioBitsPerSecond: 96000 } : undefined)
    r.ondataavailable = (e) => e.data.size && chunks.push(e.data)
    r.onstop = () => {
      release()
      const mime = (r.mimeType || 'audio/webm').split(';')[0]
      const file = new File(chunks, `${name}.${mime === 'audio/mp4' ? 'm4a' : mime === 'audio/ogg' ? 'ogg' : 'webm'}`, { type: mime })
      setUrl(URL.createObjectURL(file))
      setState('ready')
      onTake(file)
    }
    rec.current = r
    clockRef.current = { base: 0, at: performance.now() }
    setSeconds(0)
    r.start(1000)
    setState('live')
    draw()
  }

  const draw = () => {
    ctx.current = new AudioContext()
    const an = ctx.current.createAnalyser()
    an.fftSize = 1024
    ctx.current.createMediaStreamSource(stream.current).connect(an)
    const buf = new Float32Array(an.fftSize), history = []
    let last = 0, loud = performance.now()
    const loop = (now) => {
      const c = meter.current
      if (!ctx.current) return
      requestAnimationFrame(loop)
      if (!c || now - last < 45) return
      last = now
      const live = rec.current?.state === 'recording'
      if (live) {
        an.getFloatTimeDomainData(buf)
        const rms = Math.sqrt(buf.reduce((n, v) => n + v * v, 0) / buf.length)
        const v = Math.max(0, Math.min(1, (20 * Math.log10(rms + 1e-6) + 55) / 45))
        if (v > 0.25) loud = now
        setQuiet(now - loud > 4000)
        history.push(v)
        setSeconds((clockRef.current.base + now - clockRef.current.at) / 1000)
      }
      const dpr = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight
      if (c.width !== w * dpr) { c.width = w * dpr; c.height = h * dpr }
      const g = c.getContext('2d')
      g.setTransform(dpr, 0, 0, dpr, 0, 0)
      g.clearRect(0, 0, w, h)
      g.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(live ? '--red' : '--line-2')
      const n = Math.floor(w / 4)
      history.splice(0, Math.max(0, history.length - n))
      history.forEach((v, i) => { const bh = Math.max(2, v * (h - 4)); g.fillRect(w - (history.length - i) * 4, (h - bh) / 2, 2.5, bh) })
    }
    requestAnimationFrame(loop)
  }

  const pause = () => {
    const c = clockRef.current
    if (state === 'live') { rec.current.pause(); c.base += performance.now() - c.at; setState('paused') } else { rec.current.resume(); c.at = performance.now(); setState('live') }
  }
  const reset = () => { setState('idle'); setUrl(''); setSeconds(0); onTake(null) }

  return (
    <div>
      {state === 'idle' && (
        <button type="button" onClick={start} className="flex w-full flex-col items-center gap-3 rounded-xl border border-dashed border-line-2 py-9 hover:border-ink-3 hover:bg-hover">
          <span className="grid size-14 place-items-center rounded-full bg-red text-white dark:text-black"><Mic size={24} /></span>
          <span className="font-[600]">Start recording</span>
        </button>
      )}
      {(state === 'live' || state === 'paused') && (
        <div className="rounded-xl border border-line-2 px-5 py-5">
          <div className="flex items-center gap-3">
            <span className={`size-3 rounded-full bg-red ${state === 'live' ? 'rec-light' : 'opacity-30'}`} />
            <span className="num text-[24px] font-[660]" role="timer">{clock(seconds)}</span>
            <span className="hint">{state === 'paused' ? 'Paused' : quiet ? 'Very quiet. Move closer to the microphone.' : 'Recording'}</span>
            <span className="ml-auto flex gap-2">
              <button type="button" className="btn btn-line" onClick={pause}>{state === 'live' ? <><Pause size={15} />Pause</> : <><Mic size={15} />Resume</>}</button>
              <button type="button" className="btn btn-red" onClick={() => rec.current.stop()}><Square size={13} fill="currentColor" />Stop</button>
            </span>
          </div>
          <canvas ref={meter} className="mt-4 h-14 w-full" aria-hidden="true" />
        </div>
      )}
      {state === 'ready' && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line-2 px-4 py-4">
          <audio src={url} controls className="h-10 min-w-[220px] flex-1" />
          <button type="button" className="btn btn-bare" onClick={reset}><RotateCcw size={15} />Record again</button>
        </div>
      )}
      {error && <div className="mt-3"><Failure>{error}</Failure></div>}
    </div>
  )
}

