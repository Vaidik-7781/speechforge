import { useCallback, useEffect, useState } from 'react'
import { get, patch, post } from '../api'
import { useApp } from '../App'
import { Check, Dialog, Failure, Field, Select, Spinner, useToast } from '../components/ui'
import { MODELS, applyTheme, pct, when } from '../lib'

const Section = ({ title, text, children }) => (
  <section className="grid gap-x-10 gap-y-4 border-t border-line py-8 first-of-type:border-0 md:grid-cols-[240px_1fr]">
    <div><h2 className="text-[17px]">{title}</h2>{text && <p className="hint mt-1">{text}</p>}</div>
    <div className="max-w-[640px]">{children}</div>
  </section>
)

export default function SettingsPage() {
  const { user, setUser, config } = useApp()
  const toast = useToast()
  const s = user.settings
  useEffect(() => { document.title = 'Settings, SpeechForge' }, [])
  const save = async (settings) => {
    if (settings.theme) applyTheme(settings.theme)
    try { setUser(await patch('/auth/me', { settings })); toast('Saved') } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <h1 className="text-[27px]">Settings</h1>
      <Section title="Appearance">
        <div className="flex gap-2">{[['system', 'Match device'], ['light', 'Light'], ['dark', 'Dark']].map(([k, l]) => <button key={k} type="button" className="chip" aria-pressed={s.theme === k} onClick={() => save({ theme: k })}>{l}</button>)}</div>
      </Section>
      <Section title="Defaults" text="Used for new recordings. You can change them each time.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Speech model">{(id) => <Select id={id} value={s.model} onChange={(v) => save({ model: v })} options={MODELS} />}</Field>
          <Field label="Language">{(id) => <Select id={id} value={s.language} onChange={(v) => save({ language: v })} options={[{ value: 'auto', label: 'Detect automatically' }, ...config.languages.map((l) => ({ value: l.code, label: l.name }))]} />}</Field>
        </div>
        <div className="mt-4 space-y-3"><Check checked={s.translate} onChange={(v) => save({ translate: v })}>Add an English translation to other languages</Check><Check checked={s.tone} onChange={(v) => save({ tone: v })}>Estimate the tone of voice</Check></div>
      </Section>
      <Models />
      <Section title="Privacy" text="Audio, voiceprints, transcripts, names and notes are encrypted on this computer.">
        <Field label="Delete recordings automatically">{(id) => <Select id={id} className="max-w-[260px]" value={s.keep_days} onChange={(v) => save({ keep_days: Number(v) })} options={[[0, 'Never'], [7, 'After 7 days'], [30, 'After 30 days'], [90, 'After 90 days'], [365, 'After a year']].map(([value, label]) => ({ value, label }))} />}</Field>
        <Activity />
      </Section>
      <Account />
    </>
  )
}

function Models() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(() => get('/models').then(setData).catch((e) => setError(e.message)), [])
  useEffect(() => { load() }, [load])
  const busy = data?.models.some((m) => m.progress !== null)
  useEffect(() => { if (!busy) return; const t = setInterval(load, 1000); return () => clearInterval(t) }, [busy, load])
  return (
    <Section title="Models" text={data ? `Everything runs on this computer, using ${data.threads} processor ${data.threads === 1 ? 'thread' : 'threads'}.` : ''}>
      {error && <Failure>{error}</Failure>}
      {!data && !error && <Spinner />}
      <ul className="divide-y divide-line">
        {data?.models.map((m) => (
          <li key={m.key} className="flex items-center gap-4 py-3 first:pt-0">
            <div className="min-w-0 flex-1"><p className="font-[600]">{m.label}</p><p className="hint">{m.note}. {m.license}.</p>{m.error && <p className="text-[13px] text-red">{m.error}</p>}</div>
            {m.installed ? <span className="text-[13px] text-good">Installed</span> : m.progress !== null ? <span className="num flex items-center gap-2 text-[13px]"><Spinner />{m.progress > 0.995 ? 'Unpacking' : pct(m.progress)}</span>
              : <button type="button" className="btn btn-line btn-sm" onClick={() => post(`/models/${m.key}/install`).then(load).catch((e) => setError(e.message))}>Download {m.download_mb} MB</button>}
          </li>
        ))}
      </ul>
    </Section>
  )
}

function Activity() {
  const [rows, setRows] = useState(null)
  return (
    <details className="mt-6" onToggle={(e) => e.target.open && get('/auth/me/activity').then(setRows).catch(() => setRows([]))}>
      <summary className="link inline-block text-[14px]">See what happened in this account</summary>
      {rows && <ul className="mt-3 max-h-[320px] divide-y divide-line overflow-auto text-[14px]">{rows.map((r, i) => <li key={i} className="flex gap-4 py-2"><span className="min-w-0 flex-1 truncate">{r.action}{r.detail && <span className="text-ink-2">: {r.detail}</span>}</span><span className="hint shrink-0">{when(r.at)}</span></li>)}</ul>}
    </details>
  )
}

function Account() {
  const { user, setUser } = useApp()
  const toast = useToast()
  const [name, setName] = useState(user.name)
  const [pw, setPw] = useState({ current: '', new: '' })
  const [gone, setGone] = useState(false)
  const [confirm, setConfirm] = useState('')
  const act = async (fn, message) => { try { await fn(); message && toast(message); return true } catch (e) { toast(e.message, 'error') } }
  return (
    <Section title="Account" text={user.email}>
      <form className="flex max-w-[420px] items-end gap-2" onSubmit={(e) => { e.preventDefault(); act(async () => setUser(await patch('/auth/me', { name })), 'Name saved') }}>
        <div className="flex-1"><Field label="Name">{(id) => <input id={id} className="field" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />}</Field></div>
        <button className="btn btn-line !min-h-[38px]" disabled={!name.trim() || name === user.name}>Save name</button>
      </form>
      <form className="mt-6 max-w-[420px] space-y-3" onSubmit={async (e) => { e.preventDefault(); if (await act(() => post('/auth/me/password', pw), 'Password changed. Other devices were signed out.')) setPw({ current: '', new: '' }) }}>
        <Field label="Current password">{(id) => <input id={id} type="password" autoComplete="current-password" className="field" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />}</Field>
        <Field label="New password">{(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} className="field" value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} />}</Field>
        <button className="btn btn-line" disabled={!pw.current || pw.new.length < 8}>Change password</button>
      </form>
      <button type="button" className="link mt-8 text-[14px] text-red" onClick={() => { setConfirm(''); setGone(true) }}>Delete my account and everything in it</button>
      <Dialog open={gone} onClose={() => setGone(false)} title="Delete your account?">
        <form className="space-y-4" onSubmit={async (e) => { e.preventDefault(); if (await act(() => post('/auth/me/delete', { password: confirm }))) setUser(null) }}>
          <p className="text-[14px]">Every recording, transcript and registered voice will be erased. This cannot be undone.</p>
          <Field label="Your password">{(id) => <input id={id} type="password" autoComplete="current-password" className="field" value={confirm} onChange={(e) => setConfirm(e.target.value)} />}</Field>
          <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={() => setGone(false)}>Keep my account</button><button className="btn btn-red" disabled={!confirm}>Delete account</button></div>
        </form>
      </Dialog>
    </Section>
  )
}
