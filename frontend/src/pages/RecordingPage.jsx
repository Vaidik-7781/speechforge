import { AlertCircle, Check, Download, MoreHorizontal, Pause, Play, RotateCcw, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { del, get, patch, post } from '../api'
import { useApp } from '../App'
import SidePanel from '../components/SidePanel'
import Transcript from '../components/Transcript'
import { Check as CheckBox, Dialog, Dot, Failure, Field, Menu, Select, Spinner, useToast } from '../components/ui'
import VoiceScore from '../components/VoiceScore'
import { usePlayer, useTime } from '../components/player'
import { MODELS, clock, pct, plural, span, voice, when } from '../lib'

export default function RecordingPage() {
  const { id } = useParams()
  const [rec, setRec] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    try { setRec(await get(`/recordings/${id}`)); setError('') } catch (e) { setError(e.message) }
  }, [id])
  useEffect(() => { setRec(null); load() }, [load])
  useEffect(() => { if (rec) document.title = `${rec.title}, SpeechForge` }, [rec])
  if (error) return <div className="max-w-[560px]"><Failure onRetry={load}>{error}</Failure><p className="mt-4"><Link to="/" className="link">Back to recordings</Link></p></div>
  if (!rec) return <div className="py-16 text-ink-3"><Spinner size={24} /></div>
  if (rec.status !== 'done') return <Progress rec={rec} reload={load} />
  return <Workspace key={rec.finished_at} rec={rec} setRec={setRec} reload={load} />
}

/* ── while it is being processed ─────────────────────────────────────── */

function Progress({ rec, reload }) {
  const [s, setS] = useState(rec)
  const go = useNavigate()
  const toast = useToast()
  const [again, setAgain] = useState(false)
  useEffect(() => {
    if (s.status === 'failed') return
    const t = setInterval(async () => {
      try {
        const n = await get(`/recordings/${rec.id}/status`)
        setS(n)
        if (n.status === 'done') reload()
      } catch { /* the next poll will try again */ }
    }, 1200)
    return () => clearInterval(t)
  }, [rec.id, s.status, reload])
  const done = new Map((s.stages || []).map((x) => [x.key, x.seconds]))
  const failed = s.status === 'failed'
  return (
    <div className="mx-auto max-w-[620px] pt-6">
      <h1 className="text-[27px] break-words">{s.title}</h1>
      <p className="mt-1 text-ink-2">{failed ? 'This recording was not finished.' : s.status === 'queued' ? (s.ahead ? `Waiting. ${plural(s.ahead, 'recording')} ahead of it.` : 'Starting in a moment.') : `${pct(s.progress)} done${s.duration ? ` of a ${span(s.duration)} recording` : ''}. You can leave this page; it keeps going.`}</p>
      {!failed && <div className="mt-6 h-2 overflow-hidden rounded-full bg-sunk" role="progressbar" aria-valuenow={Math.round(s.progress * 100)} aria-label="Progress"><div className="h-full rounded-full bg-ink transition-[width] duration-1000" style={{ width: pct(Math.max(s.progress, 0.01), 1) }} /></div>}
      {failed && <div className="mt-6"><Failure>{s.error}</Failure></div>}
      <ol className="mt-8">
        {(s.stage_list || []).map((st) => {
          const ok = done.has(st.key), now = s.stage === st.key && !failed, bad = s.stage === st.key && failed
          return (
            <li key={st.key} className={`flex items-center gap-3 py-2 ${ok || now || bad ? '' : 'text-ink-3'}`}>
              <span className="grid size-6 place-items-center">{ok ? <Check size={18} className="text-good" /> : now ? <Spinner size={18} /> : bad ? <AlertCircle size={18} className="text-red" /> : <span className="size-2 rounded-full bg-line-2" />}</span>
              <span className={now ? 'font-[620]' : ''}>{st.label}</span>
              {ok && <span className="hint num ml-auto">{done.get(st.key) < 0.05 ? '' : `${done.get(st.key).toFixed(1)} s`}</span>}
            </li>
          )
        })}
      </ol>
      <div className="mt-7 flex gap-2">
        {failed ? (
          <>
            <button type="button" className="btn btn-main" onClick={() => setAgain(true)}>Try again</button>
            <button type="button" className="btn btn-line" onClick={async () => { try { await del(`/recordings/${rec.id}`); go('/') } catch (e) { toast(e.message, 'error') } }}>Delete recording</button>
          </>
        ) : <button type="button" className="btn btn-line" onClick={() => post(`/recordings/${rec.id}/cancel`).catch((e) => toast(e.message, 'error'))}>Stop processing</button>}
      </div>
      <ProcessDialog rec={rec} open={again} onClose={() => setAgain(false)} onStarted={() => { setAgain(false); reload(); setS({ ...s, status: 'queued', error: null, stages: [], stage: '', progress: 0 }) }} />
    </div>
  )
}

function ProcessDialog({ rec, open, onClose, onStarted, warn }) {
  const { config } = useApp()
  const o = rec.options || {}
  const [f, setF] = useState({ model: o.model || 'small', language: o.language || 'auto', speakers: o.speakers || '', noise: o.noise || 'auto', tone: o.tone ?? true, translate: o.translate ?? false })
  const [agreed, setAgreed] = useState(false)
  const ask = rec.kind !== 'demo' && !rec.consent_at      // added before consent was asked for
  const [error, setError] = useState('')
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }))
  const go = async () => {
    try { await post(`/recordings/${rec.id}/process`, { ...f, speakers: f.speakers ? Number(f.speakers) : null, consent: agreed }); onStarted() } catch (e) { setError(e.message) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Process this recording again">
      <div className="space-y-4">
        {warn && <p className="text-[14px]">This writes a new transcript. Your corrections, stars and notes will be lost.</p>}
        <Field label="Speech model">{(id) => <Select id={id} value={f.model} onChange={set('model')} options={MODELS} />}</Field>
        <Field label="Language">{(id) => <Select id={id} value={f.language} onChange={set('language')} options={[{ value: 'auto', label: 'Detect automatically' }, ...config.languages.map((l) => ({ value: l.code, label: l.name }))]} />}</Field>
        <Field label="Number of speakers" hint="Set this if voices were joined or split by mistake.">{(id) => <Select id={id} value={String(f.speakers)} onChange={set('speakers')} options={[{ value: '', label: 'Find out automatically' }, ...Array.from({ length: 12 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))]} />}</Field>
        <CheckBox checked={f.translate} onChange={set('translate')}>Add an English translation under each sentence</CheckBox>
        <CheckBox checked={f.tone} onChange={set('tone')}>Estimate the tone of voice</CheckBox>
        {ask && <div className="border-t border-line pt-4"><CheckBox checked={agreed} onChange={setAgreed}>Everyone in this recording agreed to be recorded and transcribed.</CheckBox></div>}
        {error && <Failure>{error}</Failure>}
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Cancel</button><button type="button" className="btn btn-main" disabled={ask && !agreed} onClick={go}>Process again</button></div>
      </div>
    </Dialog>
  )
}

/* ── the finished recording ──────────────────────────────────────────── */

const EXPORTS = [['docx', 'Word document'], ['txt', 'Plain text'], ['srt', 'Subtitles (SRT)'], ['vtt', 'Web subtitles (VTT)'], ['csv', 'Spreadsheet (CSV)'], ['json', 'Full data with word times (JSON)'], ['rttm', 'Speaker turns (RTTM)']]

function Workspace({ rec, setRec, reload }) {
  const [clean, setClean] = useState(false)
  const player = usePlayer(`/api/recordings/${rec.id}/audio${clean ? '?clean=true' : ''}`)
  const [solo, setSolo] = useState(null)
  const [skip, setSkip] = useState(false)
  const [query, setQuery] = useState('')
  const [about, setAbout] = useState(false)      // small screens show one side at a time
  const [dialog, setDialog] = useState(null)
  const [params] = useSearchParams()
  const go = useNavigate()
  const toast = useToast()
  const base = `/recordings/${rec.id}`

  // Hear one person, or everyone without the pauses.
  useEffect(() => {
    if (solo === null && !skip) return player.only(null)
    const spans = rec.turns.filter((t) => solo === null || t[2] === solo).map((t) => [t[0], t[1]]).sort((a, b) => a[0] - b[0])
    const joined = []
    for (const s of spans) {
      const last = joined.at(-1)
      if (last && s[0] - last[1] < 0.6) last[1] = Math.max(last[1], s[1])
      else joined.push([...s])
    }
    player.only(joined)
  }, [solo, skip, rec.turns, player])

  // When the player has scrolled away, a small one takes over at the bottom.
  const box = useRef(null)
  const [away, setAway] = useState(false)
  useEffect(() => {
    const io = new IntersectionObserver(([e]) => setAway(!e.isIntersecting))
    io.observe(box.current)
    return () => io.disconnect()
  }, [])

  const jumped = useRef(false)
  useEffect(() => {
    const t = Number(params.get('t'))
    if (!params.get('t') || jumped.current || Number.isNaN(t)) return
    jumped.current = true
    player.seek(t)
    const seg = rec.segments.find((s) => Math.abs(s.start - t) < 0.01)
    if (seg) setTimeout(() => document.getElementById(`s-${seg.id}`)?.scrollIntoView({ block: 'center' }), 80)
  }, [params, player, rec.segments])

  useEffect(() => {
    const key = (e) => {
      if (/^(INPUT|TEXTAREA|SELECT|BUTTON|SUMMARY)$/.test(e.target.tagName) && !(e.target.tagName === 'BUTTON' && e.key.startsWith('Arrow')) || e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return
      if (e.key === ' ' || e.key === 'k') { e.preventDefault(); player.toggle() }
      else if (e.key === 'ArrowLeft' || e.key === 'j') { e.preventDefault(); player.seek(player.time() - 5) }
      else if (e.key === 'ArrowRight' || e.key === 'l') { e.preventDefault(); player.seek(player.time() + 5) }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [player])

  const change = useCallback(async (fn, message) => {
    try { const r = await fn(); if (r?.segments) setRec(r); if (message) toast(message); return true } catch (e) { toast(e.message, 'error'); return false }
  }, [setRec, toast])
  const patchSeg = useCallback((sid, body, message) => change(() => patch(`${base}/segments/${sid}`, body), message), [change, base])
  const onSplit = useCallback((s) => setDialog({ kind: 'split', s }), [])
  const onNote = useCallback((s) => setDialog({ kind: 'note', s }), [])
  const close = () => setDialog(null)
  const remove = async () => { try { await del(base); toast('Recording deleted'); go('/') } catch (e) { toast(e.message, 'error') } }

  return (
    <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-[320px]">
          <h1 className="text-[27px] break-words">{rec.title}</h1>
          <p className="mt-0.5 text-[14px] text-ink-2">{when(rec.created_at)}, {span(rec.duration)}, {plural(rec.speakers.length, 'speaker')}, {rec.language_name}</p>
        </div>
        <div className="flex gap-2">
          <Menu button={<><Download size={16} />Export</>} width={270}>
            {(shut) => (
              <>
                {EXPORTS.map(([f, label]) => <a key={f} className="menu-item" href={`/api${base}/export/${f}`} download onClick={shut}>{label}</a>)}
                <hr className="my-1 border-line" />
                <a className="menu-item" href={`/api${base}/audio`} download={`${rec.title}.m4a`} onClick={shut}>Audio</a>
                {rec.has_clean && <a className="menu-item" href={`/api${base}/audio?clean=true`} download={`${rec.title} (noise reduced).m4a`} onClick={shut}>Audio with less noise</a>}
              </>
            )}
          </Menu>
          <Menu className="btn btn-line btn-icon !min-h-[36px] !w-9" label="More" button={<MoreHorizontal size={18} />}>
            {(shut) => (
              <>
                <button type="button" className="menu-item" onClick={() => { shut(); setDialog({ kind: 'title' }) }}>Rename</button>
                <button type="button" className="menu-item" onClick={() => { shut(); setDialog({ kind: 'process' }) }}>Process again</button>
                <button type="button" className="menu-item text-red" onClick={() => { shut(); setDialog({ kind: 'delete' }) }}>Delete</button>
              </>
            )}
          </Menu>
        </div>
      </div>

      <section ref={box} className={`panel z-20 mb-8 px-4 pt-4 pb-3 sm:px-5 ${rec.speakers.length <= 4 ? 'lg:[@media(min-height:800px)]:sticky lg:[@media(min-height:800px)]:top-0' : ''}`} aria-label="Player">
        <VoiceScore rec={rec} player={player} solo={solo} onSolo={setSolo} />
        <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line pt-3">
          <button type="button" className="btn btn-bare btn-icon" onClick={() => player.seek(player.time() - 10)} aria-label="Back 10 seconds" title="Back 10 seconds"><RotateCcw size={18} /></button>
          <button type="button" className="btn btn-main !size-10 !rounded-full !p-0" onClick={player.toggle} aria-label={player.playing ? 'Pause' : 'Play'} title="Space">{player.playing ? <Pause size={18} fill="currentColor" /> : <Play size={18} fill="currentColor" className="ml-0.5" />}</button>
          <button type="button" className="btn btn-bare btn-icon" onClick={() => player.seek(player.time() + 10)} aria-label="Forward 10 seconds" title="Forward 10 seconds"><RotateCw size={18} /></button>
          <Now player={player} duration={rec.duration} />
          <span className="ml-auto flex flex-wrap items-center gap-2">
            {solo !== null && <span className="hint">Hearing only {rec.speakers.find((s) => s.idx === solo)?.name}</span>}
            <button type="button" className="chip" aria-pressed={skip} onClick={() => setSkip(!skip)}>Skip silence</button>
            {rec.has_clean && <button type="button" className="chip" aria-pressed={clean} onClick={() => setClean(!clean)}>Reduce noise</button>}
            <Select label="Speed" className="w-[84px] [&>select]:!min-h-[30px] [&>select]:!py-0.5 [&>select]:text-[13px]" value={player.rate} onChange={(v) => player.setRate(Number(v))} options={[0.5, 0.75, 1, 1.25, 1.5, 2].map((r) => ({ value: r, label: `${r}×` }))} />
          </span>
        </div>
        {player.failed && <div className="mt-3"><Failure>The audio could not be played. Reload the page to try again.</Failure></div>}
      </section>

      {away && (
        <div className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-3 border-t border-line-2 bg-surface px-4 py-2.5 sm:px-6">
          <button type="button" className="btn btn-main !size-9 !min-h-0 !rounded-full !p-0" onClick={player.toggle} aria-label={player.playing ? 'Pause' : 'Play'}>{player.playing ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" className="ml-0.5" />}</button>
          <Seekbar player={player} duration={rec.duration} />
          <Now player={player} duration={rec.duration} />
        </div>
      )}

      <div className="grid items-start gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex gap-2 lg:hidden" role="group" aria-label="Show">
          <button type="button" className="chip" aria-pressed={!about} onClick={() => setAbout(false)}>Transcript</button>
          <button type="button" className="chip" aria-pressed={about} onClick={() => setAbout(true)}>Key points and people</button>
        </div>
        <div className={`min-w-0 lg:block ${about ? 'hidden' : ''}`}><Transcript rec={rec} player={player} query={query} setQuery={setQuery} onPatch={patchSeg} onSplit={onSplit} onNote={onNote} /></div>
        <aside className={`min-w-0 lg:block ${about ? '' : 'hidden'}`}>
          <SidePanel rec={rec} player={player} setQuery={(q) => { setQuery(q); setAbout(false) }} onRename={(s) => setDialog({ kind: 'speaker', s })} onEnroll={(s) => setDialog({ kind: 'enroll', s })}
            onSpeaker={(sid, body, m) => change(() => patch(`${base}/speakers/${sid}`, body), m)}
            onMerge={(a, b) => change(() => post(`${base}/speakers/merge`, { source: a.id, target: b.id }), `Joined with ${b.name}`)} />
        </aside>
      </div>

      <TextDialog open={dialog?.kind === 'title'} title="Rename recording" label="Title" action="Save title" value={rec.title} onClose={close}
        onSave={async (v) => { if (await change(() => patch(base, { title: v }), 'Title saved')) setRec({ ...rec, title: v }) }} />
      <TextDialog open={dialog?.kind === 'speaker'} title={`Rename ${dialog?.s?.name}`} label="Name" action="Save name" value={dialog?.s?.name} max={80} onClose={close}
        onSave={(v) => change(() => patch(`${base}/speakers/${dialog.s.id}`, { name: v }), 'Name saved')} />
      <TextDialog open={dialog?.kind === 'note'} title="Note" label="Your note on this sentence" action="Save note" area optional value={dialog?.s?.note || ''} max={2000} onClose={close}
        onSave={(v) => patchSeg(dialog.s.id, { note: v }, 'Note saved')} />
      <EnrollDialog s={dialog?.kind === 'enroll' ? dialog.s : null} onClose={close} onSave={(body) => change(() => post(`${base}/speakers/${dialog.s.id}/enroll`, body), `${body.name} will be recognised from now on`)} />
      <SplitDialog s={dialog?.kind === 'split' ? dialog.s : null} speakers={rec.speakers} onClose={close} onSave={(body) => change(() => post(`${base}/segments/${dialog.s.id}/split`, body), 'Sentence split')} />
      <ProcessDialog rec={rec} warn open={dialog?.kind === 'process'} onClose={close} onStarted={reload} />
      <Dialog open={dialog?.kind === 'delete'} onClose={close} title="Delete this recording?">
        <p className="mb-5 text-[14px]">The audio and the transcript will be erased from this computer. This cannot be undone.</p>
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={close}>Keep it</button><button type="button" className="btn btn-red" onClick={remove}>Delete recording</button></div>
      </Dialog>
    </>
  )
}

function Seekbar({ player, duration }) {
  const t = useTime(player, (x) => Math.round(x * 4) / 4)
  return <input type="range" className="min-w-0 flex-1 accent-[var(--red)]" min={0} max={duration} step={0.25} value={t} aria-label="Position in the recording" aria-valuetext={clock(t)} onChange={(e) => player.seek(Number(e.target.value))} />
}

function Now({ player, duration }) {
  const t = useTime(player, Math.floor)
  return <span className="num text-[14px]"><b className="font-[620]">{clock(t)}</b> <span className="text-ink-3">/ {clock(duration)}</span></span>
}

function TextDialog({ open, title, label, action, value, onSave, onClose, area, optional, max = 200 }) {
  const [v, setV] = useState('')
  useEffect(() => { if (open) setV(value || '') }, [open, value])
  const T = area ? 'textarea' : 'input'
  return (
    <Dialog open={open} onClose={onClose} title={title}>
      <form onSubmit={async (e) => { e.preventDefault(); await onSave(v.trim()); onClose() }}>
        <Field label={label}>{(id) => <T id={id} className="field" autoFocus maxLength={max} rows={area ? 4 : undefined} value={v} onChange={(e) => setV(e.target.value)} />}</Field>
        <div className="mt-5 flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Cancel</button><button className="btn btn-main" disabled={!optional && !v.trim()}>{action}</button></div>
      </form>
    </Dialog>
  )
}

function EnrollDialog({ s, onClose, onSave }) {
  const [name, setName] = useState('')
  const [ok, setOk] = useState(false)
  useEffect(() => { if (s) { setName(/^Speaker \d+$/.test(s.name) ? '' : s.name); setOk(false) } }, [s])
  return (
    <Dialog open={!!s} onClose={onClose} title="Register this voice">
      <form className="space-y-4" onSubmit={async (e) => { e.preventDefault(); await onSave({ name: name.trim(), consent: ok }); onClose() }}>
        <p className="text-[14px]">SpeechForge stores a voiceprint, a list of 256 numbers, and suggests this name when a similar voice turns up again.</p>
        <Field label="Name">{(id) => <input id={id} className="field" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <CheckBox checked={ok} onChange={setOk}>{name.trim() || 'This person'} agreed to have their voice registered here.</CheckBox>
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Cancel</button><button className="btn btn-main" disabled={!name.trim() || !ok}>Register voice</button></div>
      </form>
    </Dialog>
  )
}

function SplitDialog({ s, speakers, onClose, onSave }) {
  const [at, setAt] = useState(null)
  const [who, setWho] = useState('')
  useEffect(() => { if (s) { setAt(null); setWho(s.speaker_id) } }, [s])
  const second = useMemo(() => speakers.find((p) => p.id === who), [speakers, who])
  return (
    <Dialog open={!!s} onClose={onClose} title="Split sentence" wide>
      {s && (
        <>
          <p className="mb-3 text-[14px]">Choose the first word of the second part.</p>
          <p className="speech rounded-lg bg-page p-4">{s.words.map((w, i) => <button key={i} type="button" disabled={i === 0} onClick={() => setAt(i)} className={`mr-1 rounded px-0.5 ${i === 0 ? '' : 'hover:bg-sunk'}`} style={at !== null && i >= at && second ? { background: `color-mix(in oklab, ${voice(second.idx)} 24%, transparent)` } : undefined}>{w[0]}</button>)}</p>
          {speakers.length > 1 && <div className="mt-4"><p className="mb-1.5 text-[14px] font-[580]">Second part said by</p><div className="flex flex-wrap gap-2">{speakers.map((p) => <button key={p.id} type="button" className="chip" aria-pressed={who === p.id} onClick={() => setWho(p.id)}><Dot idx={p.idx} />{p.name}</button>)}</div></div>}
          <div className="mt-5 flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Cancel</button><button type="button" className="btn btn-main" disabled={at === null} onClick={async () => { await onSave({ word: at, speaker_id: who }); onClose() }}>Split sentence</button></div>
        </>
      )}
    </Dialog>
  )
}
