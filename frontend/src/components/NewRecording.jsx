import { ChevronDown, FileAudio, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { post, upload } from '../api'
import { useApp } from '../App'
import { MODELS, pct } from '../lib'
import Recorder from './Recorder'
import { Check, Failure, Field, Select, Spinner, useToast } from './ui'

const ACCEPT = 'audio/*,video/mp4,video/webm,video/quicktime,video/x-matroska,.mkv,.m4a,.opus,.amr,.wma,.flac'

export default function NewRecording({ onAdded }) {
  const { user, config } = useApp()
  const go = useNavigate()
  const toast = useToast()
  const [mode, setMode] = useState('file')
  const [files, setFiles] = useState([])
  const [take, setTake] = useState(null)
  const [url, setUrl] = useState('')
  const [over, setOver] = useState(false)
  const [agreed, setAgreed] = useState(false)      // asked again for every recording
  const [sent, setSent] = useState(null)
  const [error, setError] = useState('')
  const pick = useRef(null)
  const d = user.settings
  const [opt, setOpt] = useState({ language: d.language, model: d.model, speakers: '', noise: 'auto', tone: d.tone, translate: d.translate })
  const set = (k) => (v) => setOpt((o) => ({ ...o, [k]: v }))

  const add = (list) => {
    const max = config.max_upload_mb * 1024 * 1024
    const big = [...list].find((f) => f.size > max)
    if (big) return setError(`${big.name} is larger than the ${config.max_upload_mb} MB limit.`)
    setError('')
    setFiles([...list].slice(0, 20))
  }
  const chosen = mode === 'file' ? files.length : mode === 'mic' ? take : url.trim()
  const ready = chosen && agreed

  const submit = async (e) => {
    e.preventDefault()
    if (!ready || sent !== null) return
    setError('')
    setSent(0)
    const speakers = opt.speakers ? Number(opt.speakers) : null
    try {
      let last
      if (mode === 'link') last = await post('/recordings/link', { ...opt, speakers, url: url.trim(), consent: true })
      else {
        const items = mode === 'file' ? files : [take]
        for (const [i, f] of items.entries()) {
          const form = new FormData()
          form.append('file', f)
          form.append('consent', 'true')
          form.append('kind', mode === 'mic' ? 'mic' : 'upload')
          if (mode === 'mic') form.append('title', `Recording, ${new Date().toLocaleString([], { day: 'numeric', month: 'long', hour: 'numeric', minute: '2-digit' })}`)
          Object.entries({ ...opt, speakers }).forEach(([k, v]) => v !== null && v !== '' && form.append(k, v))
          last = await upload('/recordings', form, (p) => setSent((i + p) / items.length))
        }
        if (items.length > 1) {
          toast(`${items.length} recordings added`)
          setFiles([])
          setAgreed(false)
          setSent(null)
          return onAdded()
        }
      }
      go(`/r/${last.id}`)
    } catch (err) {
      setError(err.message)
      setSent(null)
      onAdded()
    }
  }

  const modes = [['file', 'Upload a file'], ['mic', 'Record'], ...(config.links ? [['link', 'From a link']] : [])]
  return (
    <form className="panel px-5 pt-1 pb-5" onSubmit={submit}>
      <div className="mb-5 border-b border-line" role="tablist" aria-label="Where the audio comes from">
        {modes.map(([k, label]) => <button key={k} type="button" role="tab" aria-selected={mode === k} className="tab" onClick={() => { setMode(k); setError('') }}>{label}</button>)}
      </div>

      {mode === 'file' && (
        <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }}>
          <input ref={pick} type="file" multiple accept={ACCEPT} className="sr-only" aria-label="Audio or video files" onChange={(e) => { add(e.target.files); e.target.value = '' }} />
          <button type="button" onClick={() => pick.current.click()} className={`flex w-full flex-col items-center gap-2 rounded-xl border border-dashed px-4 py-9 text-center ${over ? 'border-ink bg-hover' : 'border-line-2 hover:border-ink-3 hover:bg-hover'}`}>
            {files.length ? <FileAudio size={26} /> : <Upload size={26} />}
            <span className="font-[600]">{files.length === 1 ? files[0].name : files.length ? `${files.length} files chosen` : 'Drop audio or video here, or choose a file'}</span>
            <span className="hint">{files.length ? 'Choose something else' : `MP3, WAV, M4A, FLAC, OGG, WebM, MP4 and more, up to ${config.max_upload_mb} MB and ${config.max_minutes / 60} hours`}</span>
          </button>
        </div>
      )}
      {mode === 'mic' && <Recorder onTake={setTake} />}
      {mode === 'link' && (
        <Field label="Link to audio or video" hint="A direct file link, or a page from YouTube and other sites that yt-dlp supports. Only use recordings you have permission to use.">
          {(id) => <input id={id} type="url" className="field" placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />}
        </Field>
      )}

      <div className="mt-5 grid gap-4 sm:grid-cols-3">
        <Field label="Language">{(id) => <Select id={id} value={opt.language} onChange={set('language')} options={[{ value: 'auto', label: 'Detect automatically' }, ...config.languages.map((l) => ({ value: l.code, label: l.name }))]} />}</Field>
        <Field label="Number of speakers">{(id) => <Select id={id} value={opt.speakers} onChange={set('speakers')} options={[{ value: '', label: 'Find out automatically' }, ...Array.from({ length: 12 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))]} />}</Field>
        <Field label="Speech model">{(id) => <Select id={id} value={opt.model} onChange={set('model')} options={MODELS} />}</Field>
      </div>
      <details className="group mt-4">
        <summary className="inline-flex list-none items-center gap-1.5 text-[14px] font-[580] text-ink-2 hover:text-ink"><ChevronDown size={16} className="-rotate-90 transition-transform group-open:rotate-0" />More options</summary>
        <div className="mt-3 grid gap-4 sm:grid-cols-3">
          <Field label="Noise reduction for recognition">{(id) => <Select id={id} value={opt.noise} onChange={set('noise')} options={[{ value: 'auto', label: 'Only when it is noisy' }, { value: 'on', label: 'Always' }, { value: 'off', label: 'Never' }]} />}</Field>
          <div className="space-y-3 sm:col-span-2 sm:pt-6">
            <Check checked={opt.translate} onChange={set('translate')}>Add an English translation under each sentence</Check>
            <Check checked={opt.tone} onChange={set('tone')} hint="An experimental estimate from the sound of the voice.">Estimate the tone of voice</Check>
          </div>
        </div>
      </details>

      {error && <div className="mt-4"><Failure>{error}</Failure></div>}
      <div className="mt-5 border-t border-line pt-4">
        <Check checked={agreed} onChange={setAgreed}>Everyone in {files.length > 1 && mode === 'file' ? 'these recordings' : 'this recording'} agreed to be recorded and transcribed.</Check>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-4">
        <button className="btn btn-main !min-h-[40px] !px-5" disabled={!ready || sent !== null}>{sent !== null && <Spinner />}{sent !== null ? (mode === 'link' || sent >= 1 ? 'Starting' : `Uploading ${pct(sent)}`) : 'Transcribe'}</button>
        <span className="hint">{chosen && !agreed ? 'Tick the box above to continue.' : 'The audio stays on this computer.'}</span>
      </div>
    </form>
  )
}
