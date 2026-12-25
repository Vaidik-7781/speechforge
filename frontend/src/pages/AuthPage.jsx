import { useEffect, useRef, useState } from 'react'
import { post } from '../api'
import { useApp } from '../App'
import { Failure, Field, Mark, Spinner } from '../components/ui'
import { clock, voice } from '../lib'
import sample from '../sample.json'

export default function AuthPage() {
  const { setUser, config } = useApp()
  const [mode, setMode] = useState('in')
  const [f, setF] = useState({ name: '', email: '', password: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  useEffect(() => { document.title = 'SpeechForge' }, [])
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setError('')
    try { setUser((await post(mode === 'in' ? '/auth/login' : '/auth/register', f)).user) } catch (err) { setError(err.message); setBusy(false) }
  }
  const create = mode === 'new'
  return (
    <main className="min-h-dvh bg-surface lg:grid lg:grid-cols-[1fr_440px]">
      <section className="flex flex-col justify-between gap-10 bg-page px-6 py-8 sm:px-12 lg:py-12">
        <p className="flex items-center gap-2.5 text-[18px] font-[720] tracking-[-0.02em]"><Mark />SpeechForge</p>
        <div className="max-w-[820px]">
          <h1 className="max-w-[15ch] text-[clamp(34px,5.4vw,62px)] leading-[1.02] font-[740] tracking-[-0.035em]">See who said what, and when.</h1>
          <p className="mt-5 max-w-[54ch] text-[17px] text-ink-2">Give it a meeting, a class or an interview. It separates the voices, writes down every word and lets you jump to any moment.</p>
          <LiveScore />
        </div>
        <p className="hint max-w-[70ch]">Everything runs on this computer. Recordings and voices are encrypted, and nothing is sent to the cloud.</p>
      </section>
      <section className="flex flex-col justify-center px-6 py-12 sm:px-12">
        <form className="mx-auto w-full max-w-[340px]" onSubmit={submit}>
          <h2 className="mb-6 text-[24px]">{create ? 'Create your account' : 'Sign in'}</h2>
          <div className="space-y-4">
            {create && <Field label="Name">{(id) => <input id={id} className="field" autoComplete="name" required maxLength={80} value={f.name} onChange={set('name')} />}</Field>}
            <Field label="Email">{(id) => <input id={id} type="email" className="field" autoComplete="email" required value={f.email} onChange={set('email')} />}</Field>
            <Field label="Password" hint={create ? 'At least 8 characters. The account exists only on this computer.' : ''}>{(id) => <input id={id} type="password" className="field" autoComplete={create ? 'new-password' : 'current-password'} required minLength={create ? 8 : 1} value={f.password} onChange={set('password')} />}</Field>
            {error && <Failure>{error}</Failure>}
            <button className="btn btn-main !min-h-[42px] w-full" disabled={busy}>{busy && <Spinner />}{create ? 'Create account' : 'Sign in'}</button>
          </div>
          {(config.signup || create) && <p className="mt-6 text-[14px] text-ink-2">{create ? 'Already have an account?' : 'New here?'} <button type="button" className="link font-[600] text-ink" onClick={() => { setMode(create ? 'in' : 'new'); setError('') }}>{create ? 'Sign in' : 'Create an account'}</button></p>}
        </form>
      </section>
    </main>
  )
}

/** The real result for the sample meeting, played back silently: lanes above, words below. */
function LiveScore() {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches
  const [t, setT] = useState(still ? 24 : 0)
  const start = useRef(0)
  useEffect(() => {
    if (still) return
    let raf = 0, last = 0
    const loop = (now) => {
      start.current ||= now
      if (now - last > 60) { last = now; setT(((now - start.current) / 1000 * 1.25) % sample.duration) }
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [still])
  const lane = 46, W = 800
  const line = sample.lines.findLast((l) => l[0] <= t) || sample.lines[0]
  const who = sample.speakers.find((s) => s.idx === line[2])
  return (
    <figure className="mt-10" aria-label="Example: a meeting with three speakers, shown as one lane per person">
      <div className="flex gap-4">
        <div className="shrink-0" aria-hidden="true">{sample.speakers.map((s) => <p key={s.idx} className="flex items-center text-[14px] font-[600]" style={{ height: lane }}>{s.name}</p>)}</div>
        <svg viewBox={`0 0 ${W} ${lane * 3}`} preserveAspectRatio="none" className="h-[138px] min-w-0 flex-1" aria-hidden="true">
          {sample.speakers.map((s, i) => <line key={s.idx} x1="0" x2={W} y1={i * lane + lane / 2} y2={i * lane + lane / 2} stroke="var(--line-2)" />)}
          {sample.turns.flatMap(([a, b, k]) => {
            const n = sample.peaks.length, out = []
            for (let i = Math.floor(a / sample.duration * n); i < b / sample.duration * n && i < n; i++) {
              const h = Math.max(3, sample.peaks[i] / 100 * (lane - 10)), at = i / n * sample.duration
              out.push(<rect key={`${k}-${i}`} x={i / n * W} width={W / n * 0.62} y={k * lane + (lane - h) / 2} height={h} fill={voice(k)} opacity={at <= t ? 1 : 0.32} />)
            }
            return out
          })}
          <rect x={t / sample.duration * W} width="2" height={lane * 3} fill="var(--red)" />
        </svg>
      </div>
      <figcaption className="mt-5 min-h-[92px] border-l-[3px] pl-4" style={{ borderColor: voice(line[2]) }} aria-hidden="true">
        <p className="text-[14px]"><b className="font-[650]">{who?.name}</b> <span className="num ml-1 text-ink-3">{clock(line[0])}</span></p>
        <p className="font-speech text-[21px] leading-snug">{line[3]}</p>
      </figcaption>
    </figure>
  )
}
