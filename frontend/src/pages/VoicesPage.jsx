import { FileAudio, MoreHorizontal, Trash2, Upload } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { del, get, patch, upload } from '../api'
import Recorder from '../components/Recorder'
import { Check, Dialog, Failure, Field, Menu, Spinner, useToast } from '../components/ui'
import { plural, span } from '../lib'

const SCRIPT = 'The library opens at nine, but on Fridays we meet near the old stone bridge. Bring a blue jacket, five fresh oranges and that huge map. If the weather changes, please call me before you leave, and I will choose another place for all of us.'

export default function VoicesPage() {
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [dialog, setDialog] = useState(null)
  const toast = useToast()
  const load = useCallback(async () => { try { setList(await get('/voices')); setError('') } catch (e) { setError(e.message) } }, [])
  useEffect(() => { document.title = 'Voices, SpeechForge'; load() }, [load])
  const run = async (fn, message) => { try { await fn(); toast(message); load() } catch (e) { toast(e.message, 'error') } setDialog(null) }
  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[27px]">Voices</h1>
          <p className="mt-1 max-w-[64ch] text-ink-2">Register the people you record often, and their names appear in new transcripts by themselves. Everyone else is called Speaker 1, Speaker 2 and so on.</p>
        </div>
        <div className="flex gap-2">
          {list?.length > 0 && <button type="button" className="btn btn-line" onClick={() => setDialog({ kind: 'test' })}>Whose voice is this?</button>}
          <button type="button" className="btn btn-main" onClick={() => setDialog({ kind: 'new' })}>Register a voice</button>
        </div>
      </div>
      <div className="mt-7">
        {error && <Failure onRetry={load}>{error}</Failure>}
        {!list && !error && <Spinner size={22} />}
        {list?.length === 0 && <div className="panel px-6 py-8"><h2 className="text-[17px]">No voices registered</h2><p className="mt-1 max-w-[60ch] text-ink-2">You need about 15 seconds of one person speaking. Record it here, upload a clip, or open a finished recording and register someone from the People tab.</p></div>}
        {list?.length > 0 && (
          <ul className="panel divide-y divide-line">
            {list.map((v) => (
              <li key={v.id} className="flex items-center gap-4 px-5 py-4">
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-[17px]">{v.name}</h2>
                  <p className="hint">{plural(v.samples.length, 'sample')}, {span(v.seconds)} of speech{v.heard_in > 0 && <>, heard in <Link className="link" to={`/search?speaker=${encodeURIComponent(v.name)}`}>{plural(v.heard_in, 'recording')}</Link></>}. Agreed on {new Date(v.consent_at).toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' })}.</p>
                </div>
                <Quality v={v} />
                <Menu className="btn btn-bare btn-icon" label={`Options for ${v.name}`} button={<MoreHorizontal size={18} />}>
                  {(close) => (
                    <>
                      <button type="button" className="menu-item" onClick={() => { close(); setDialog({ kind: 'sample', v }) }}>Add a sample</button>
                      <button type="button" className="menu-item" onClick={() => { close(); setDialog({ kind: 'samples', v }) }}>See samples</button>
                      <button type="button" className="menu-item" onClick={() => { close(); setDialog({ kind: 'rename', v }) }}>Rename</button>
                      <button type="button" className="menu-item text-red" onClick={() => { close(); setDialog({ kind: 'delete', v }) }}><Trash2 size={15} />Delete</button>
                    </>
                  )}
                </Menu>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className="hint mt-5 max-w-[76ch]">Only the voiceprint is stored, encrypted, and never the sample itself. A match means two voices sound alike. Do not use it as proof of identity.</p>

      <VoiceDialog open={dialog?.kind === 'new' || dialog?.kind === 'sample'} to={dialog?.v} onClose={() => setDialog(null)} onDone={(m) => { setDialog(null); toast(m); load() }} />
      <TestDialog open={dialog?.kind === 'test'} onClose={() => setDialog(null)} />
      <Dialog open={dialog?.kind === 'samples'} onClose={() => setDialog(null)} title={`${dialog?.v?.name}'s samples`}>
        <ul className="divide-y divide-line">
          {dialog?.v?.samples.map((s) => (
            <li key={s.id} className="flex items-center gap-3 py-2.5 text-[14px]">
              <span className="min-w-0 flex-1"><span className="block truncate">{s.source || 'Sample'}</span><span className="hint">{span(s.seconds)}, {s.quality} quality</span></span>
              {dialog.v.samples.length > 1 && <button type="button" className="btn btn-bare btn-sm" onClick={() => run(() => del(`/voices/${dialog.v.id}/samples/${s.id}`), 'Sample removed')}>Remove</button>}
            </li>
          ))}
        </ul>
      </Dialog>
      <RenameDialog v={dialog?.kind === 'rename' ? dialog.v : null} onClose={() => setDialog(null)} onSave={(name) => run(() => patch(`/voices/${dialog.v.id}`, { name }), 'Name saved')} />
      <Dialog open={dialog?.kind === 'delete'} onClose={() => setDialog(null)} title={`Delete ${dialog?.v?.name}'s voice?`}>
        <p className="mb-5 text-[14px]">The voiceprint will be erased and new recordings will no longer recognise {dialog?.v?.name}. Names in existing transcripts stay.</p>
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={() => setDialog(null)}>Keep it</button><button type="button" className="btn btn-red" onClick={() => run(() => del(`/voices/${dialog.v.id}`), 'Voice deleted')}>Delete voice</button></div>
      </Dialog>
    </>
  )
}

function Quality({ v }) {
  const best = v.samples.some((s) => s.quality === 'good') ? 'good' : v.samples.some((s) => s.quality === 'fair') ? 'fair' : 'weak'
  const text = { good: 'Good sample', fair: 'Fair sample', weak: 'Weak sample' }[best]
  return <span className={`hidden rounded px-2 py-0.5 text-[13px] sm:inline ${best === 'good' ? 'bg-good-soft text-good' : 'bg-warn-soft text-warn'}`} title={best === 'good' ? '' : 'Add a longer or quieter sample for more reliable matches'}>{text}</span>
}

function ClipInput({ onClip, clip }) {
  const [mode, setMode] = useState('mic')
  const pick = useRef(null)
  return (
    <div>
      <div className="mb-4 border-b border-line" role="tablist" aria-label="Voice sample">
        {[['mic', 'Record'], ['file', 'Upload a clip']].map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={mode === k} className="tab" onClick={() => { setMode(k); onClip(null) }}>{l}</button>)}
      </div>
      {mode === 'mic' ? <Recorder onTake={onClip} name="Voice sample" /> : (
        <>
          <input ref={pick} type="file" accept="audio/*,.m4a,.opus,.flac,.webm" className="sr-only" aria-label="Voice clip" onChange={(e) => onClip(e.target.files[0] || null)} />
          <button type="button" className="flex w-full flex-col items-center gap-2 rounded-xl border border-dashed border-line-2 py-7 hover:border-ink-3 hover:bg-hover" onClick={() => pick.current.click()}>{clip ? <FileAudio size={22} /> : <Upload size={22} />}<span className="font-[600]">{clip ? clip.name : 'Choose an audio clip'}</span></button>
        </>
      )}
    </div>
  )
}

function VoiceDialog({ open, to, onClose, onDone }) {
  const [name, setName] = useState('')
  const [clip, setClip] = useState(null)
  const [ok, setOk] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { if (open) { setName(''); setClip(null); setOk(false); setError(''); setBusy(false) } }, [open])
  const save = async (e) => {
    e.preventDefault()
    setBusy(true); setError('')
    const form = new FormData()
    form.append('file', clip)
    if (!to) { form.append('name', name.trim()); form.append('consent', 'true') }
    try { await upload(to ? `/voices/${to.id}/samples` : '/voices', form); onDone(to ? 'Sample added' : `${name.trim()} is registered`) } catch (err) { setError(err.message); setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title={to ? `Add a sample of ${to.name}` : 'Register a voice'} wide>
      <form className="space-y-5" onSubmit={save}>
        {!to && <Field label="Name">{(id) => <input id={id} className="field" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />}</Field>}
        <div><p className="mb-2 text-[14px]">Record at least 15 seconds in a quiet room, with only this person speaking. They can read this aloud, or talk about anything:</p><p className="border-l-2 border-line-2 pl-3 font-speech text-[16px] leading-snug">{SCRIPT}</p></div>
        <ClipInput clip={clip} onClip={setClip} />
        {!to && <Check checked={ok} onChange={setOk}>{name.trim() || 'This person'} agreed to have their voice registered here.</Check>}
        {error && <Failure>{error}</Failure>}
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Cancel</button><button className="btn btn-main" disabled={busy || !clip || (!to && (!ok || !name.trim()))}>{busy && <Spinner />}{busy ? 'Checking the sample' : to ? 'Add sample' : 'Register voice'}</button></div>
      </form>
    </Dialog>
  )
}

function TestDialog({ open, onClose }) {
  const [clip, setClip] = useState(null)
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { if (open) { setClip(null); setRes(null); setError('') } }, [open])
  const run = async () => {
    setBusy(true); setError(''); setRes(null)
    const form = new FormData()
    form.append('file', clip)
    try { setRes(await upload('/voices/identify', form)) } catch (e) { setError(e.message) }
    setBusy(false)
  }
  return (
    <Dialog open={open} onClose={onClose} title="Whose voice is this?" wide>
      <div className="space-y-5">
        <p className="text-[14px]">Compare a clip with the registered voices. The clip is not kept.</p>
        <ClipInput clip={clip} onClip={(c) => { setClip(c); setRes(null) }} />
        {error && <Failure>{error}</Failure>}
        {res && (
          <div>
            <p className="mb-3 font-[620]">{res.results[0]?.state === 'matched' ? `Sounds like ${res.results[0].name}` : res.results[0]?.state === 'possible' ? `Might be ${res.results[0].name}, but it is not certain` : 'Not a voice you registered'}</p>
            <ul className="space-y-2.5">{res.results.slice(0, 6).map((r) => (
              <li key={r.id} className="grid grid-cols-[120px_1fr_44px] items-center gap-3 text-[14px]"><span className="truncate">{r.name}</span>
                <span className="relative h-2 rounded-r bg-sunk"><span className={`block h-full rounded-r ${r.state === 'matched' ? 'bg-ink' : 'bg-line-2'}`} style={{ width: `${Math.min(100, r.score * 100)}%` }} /><span className="absolute -top-1 h-4 w-px bg-ink" style={{ left: `${res.threshold * 100}%` }} title="Needed for a match" /></span>
                <span className="num text-right">{r.score.toFixed(2)}</span></li>
            ))}</ul>
            <p className="hint mt-3">The line marks the similarity needed for a match, {res.threshold.toFixed(2)}.</p>
          </div>
        )}
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Close</button><button type="button" className="btn btn-main" disabled={!clip || busy} onClick={run}>{busy && <Spinner />}Compare</button></div>
      </div>
    </Dialog>
  )
}

function RenameDialog({ v, onClose, onSave }) {
  const [name, setName] = useState('')
  useEffect(() => { if (v) setName(v.name) }, [v])
  return (
    <Dialog open={!!v} onClose={onClose} title="Rename voice">
      <form onSubmit={(e) => { e.preventDefault(); onSave(name.trim()) }}>
        <Field label="Name" hint="Transcripts where this voice was matched are updated too.">{(id) => <input id={id} className="field" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <div className="mt-5 flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={onClose}>Cancel</button><button className="btn btn-main" disabled={!name.trim()}>Save name</button></div>
      </form>
    </Dialog>
  )
}
