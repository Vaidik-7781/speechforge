import { MoreHorizontal, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { del, get, post } from '../api'
import NewRecording from '../components/NewRecording'
import { Dialog, Dot, Failure, Menu, Spinner, Strip, useToast } from '../components/ui'
import { pct, plural, span, when } from '../lib'

export default function LibraryPage() {
  const [list, setList] = useState(null)
  const [stats, setStats] = useState(null)
  const [error, setError] = useState('')
  const [removing, setRemoving] = useState(null)
  const toast = useToast()

  const load = useCallback(async () => {
    try { const [a, b] = await Promise.all([get('/recordings'), get('/stats')]); setList(a); setStats(b); setError('') } catch (e) { setError(e.message) }
  }, [])
  useEffect(() => { document.title = 'Recordings, SpeechForge'; load() }, [load])
  const busy = list?.some((r) => r.status === 'queued' || r.status === 'running')
  useEffect(() => {
    if (!busy) return
    const t = setInterval(load, 2500)
    return () => clearInterval(t)
  }, [busy, load])

  const remove = async () => {
    const r = removing
    setRemoving(null)
    try { await del(`/recordings/${r.id}`); toast('Recording deleted'); load() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <>
      <div className="mb-5 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h1 className="text-[27px]">New recording</h1>
        {stats?.recordings > 0 && <p className="hint">{plural(stats.recordings, 'recording')}, {span(stats.seconds)} of speech, {plural(stats.sentences, 'sentence')} you can search</p>}
      </div>
      <NewRecording onAdded={load} />
      <h2 className="mt-11 mb-3 text-[20px]">Your recordings</h2>
      {error && <Failure onRetry={load}>{error}</Failure>}
      {!list && !error && <div className="py-10 text-ink-3"><Spinner size={22} /></div>}
      {list?.length === 0 && <Empty />}
      {list?.length > 0 && <ul className="panel divide-y divide-line">{list.map((r) => <Row key={r.id} r={r} onRemove={() => setRemoving(r)} />)}</ul>}
      {list?.length > 0 && !list.some((r) => r.kind === 'demo') && <p className="mt-4"><SampleButton className="link text-[14px] text-ink-2" text="Add the sample meeting" /></p>}
      <Dialog open={!!removing} onClose={() => setRemoving(null)} title="Delete this recording?">
        <p className="mb-5 text-[14px]">“{removing?.title}”, its audio and its transcript will be erased from this computer. This cannot be undone.</p>
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-bare" onClick={() => setRemoving(null)}>Keep it</button><button type="button" className="btn btn-red" onClick={remove}>Delete recording</button></div>
      </Dialog>
    </>
  )
}

function SampleButton({ className, text }) {
  const go = useNavigate()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  return (
    <button type="button" className={className} disabled={busy} onClick={async () => {
      setBusy(true)
      try { go(`/r/${(await post('/recordings/demo', { voices: true })).id}`) } catch (e) { toast(e.message, 'error'); setBusy(false) }
    }}>{busy && <Spinner />}{busy ? 'Learning the sample voices' : text}</button>
  )
}

const Empty = () => (
  <div className="panel flex flex-wrap items-center gap-x-10 gap-y-5 px-6 py-8">
    <div className="min-w-[260px] flex-1">
      <h3 className="text-[17px]">Nothing here yet</h3>
      <p className="mt-1 max-w-[58ch] text-ink-2">Add a recording above, or try the sample: a 90-second meeting with three computer-made voices. Two of them are registered for you, so you can see how matching works and what happens with a voice it does not know.</p>
    </div>
    <SampleButton className="btn btn-line" text="Try the sample meeting" />
  </div>
)

function Row({ r, onRemove }) {
  const working = r.status === 'queued' || r.status === 'running'
  return (
    <li className="group relative flex items-center gap-4 px-5 py-3.5 first:rounded-t-xl last:rounded-b-xl hover:bg-hover">
      <div className="min-w-0 flex-1">
        <Link to={`/r/${r.id}`} className="block truncate font-[620] after:absolute after:inset-0">{r.title}</Link>
        {working ? <p className="hint">{r.stage_label}{r.status === 'running' && `, ${pct(r.progress)}`}</p>
          : r.status === 'failed' ? <p className="truncate text-[13px] text-red">{r.error}</p>
          : (
            <p className="mt-0.5 flex flex-wrap gap-x-3.5 gap-y-0.5 text-[13px] text-ink-2">
              {r.speakers.slice(0, 5).map((s) => <span key={s.id} className="inline-flex items-center gap-1.5"><Dot idx={s.idx} size={8} />{s.name}</span>)}
              {r.speakers.length > 5 && <span>and {r.speakers.length - 5} more</span>}
            </p>
          )}
      </div>
      {working ? <div className="h-1.5 w-[120px] overflow-hidden rounded-full bg-sunk sm:w-[260px]" role="progressbar" aria-label="Progress" aria-valuenow={Math.round(r.progress * 100)}><div className="h-full rounded-full bg-ink transition-[width] duration-700" style={{ width: pct(Math.max(r.progress, 0.01), 1) }} /></div>
        : <Strip bins={r.strip} speakers={r.speakers} className="hidden h-7 w-[260px] md:block" />}
      <div className="hidden w-[120px] text-right text-[13px] text-ink-2 sm:block"><p className="num">{r.duration > 0 && span(r.duration)}</p><p className="hint">{when(r.created_at)}</p></div>
      <span className="relative z-10"><Menu className="btn btn-bare btn-icon" label={`Options for ${r.title}`} button={<MoreHorizontal size={18} />}>{(close) => <button type="button" className="menu-item text-red" onClick={() => { close(); onRemove() }}><Trash2 size={15} />Delete</button>}</Menu></span>
    </li>
  )
}
