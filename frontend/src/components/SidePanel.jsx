import { CalendarClock, Check, MoreHorizontal, ShieldAlert, X } from 'lucide-react'
import { useState } from 'react'
import { get, post } from '../api'
import { clock, pct, plural, span, voice } from '../lib'
import { Dot, Failure, Field, Menu, Spinner } from './ui'

export default function SidePanel(props) {
  const [tab, setTab] = useState('points')
  const tabs = [['points', 'Key points'], ['people', 'People'], ['accuracy', 'Accuracy'], ['details', 'Details']]
  return (
    <div className="panel">
      <div className="flex overflow-x-auto border-b border-line px-5" role="tablist" aria-label="About this recording">
        {tabs.map(([k, label]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className="tab whitespace-nowrap" onClick={() => setTab(k)}>{label}</button>)}
      </div>
      <div className="p-5" role="tabpanel">
        {tab === 'points' && <Points {...props} />}
        {tab === 'people' && <People {...props} />}
        {tab === 'accuracy' && <Accuracy {...props} />}
        {tab === 'details' && <Details {...props} />}
      </div>
    </div>
  )
}

function Quote({ q, rec, player, children }) {
  const sp = rec.speakers.find((s) => s.id === q.speaker_id)
  return (
    <li>
      <button type="button" className="group -mx-2 block w-[calc(100%+16px)] rounded-lg px-2 py-1.5 text-left hover:bg-hover" onClick={() => player.seek(q.start, true)}>
        <span className="block font-speech text-[15.5px] leading-snug" dir="auto">{q.text}</span>
        <span className="hint mt-0.5 flex items-center gap-1.5">{sp && <Dot idx={sp.idx} size={7} />}{sp?.name}<span className="num">{clock(q.start)}</span>{children}</span>
      </button>
    </li>
  )
}

const Group = ({ title, children }) => <section className="mb-6 last:mb-0"><h3 className="mb-1.5 text-[15px]">{title}</h3>{children}</section>

function Points({ rec, player, setQuery }) {
  const i = rec.insights
  if (!i) return null
  const none = !i.summary.length && !i.actions.length && !i.decisions.length && !i.questions.length
  return (
    <>
      {none && <p className="hint">This recording is too short to pick out key points.</p>}
      {i.summary.length > 0 && <Group title="Summary"><ul>{i.summary.map((q) => <Quote key={q.segment_id} q={q} rec={rec} player={player} />)}</ul></Group>}
      {i.actions.length > 0 && (
        <Group title="Action items"><ul>{i.actions.map((q) => (
          <Quote key={q.segment_id} q={q} rec={rec} player={player}>{q.due && <span className="ml-1 inline-flex items-center gap-1 rounded bg-warn-soft px-1.5 text-warn"><CalendarClock size={12} />{q.due}</span>}</Quote>
        ))}</ul></Group>
      )}
      {i.decisions.length > 0 && <Group title="Decisions"><ul>{i.decisions.map((q) => <Quote key={q.segment_id} q={q} rec={rec} player={player} />)}</ul></Group>}
      {i.questions.length > 0 && (
        <Group title="Questions"><ul>{i.questions.map((q) => (
          <div key={q.segment_id}><Quote q={q} rec={rec} player={player} />{q.answer && <div className="ml-3 border-l-2 border-line pl-3"><ul><Quote q={q.answer} rec={rec} player={player} /></ul></div>}</div>
        ))}</ul></Group>
      )}
      {i.chapters.length > 0 && (
        <Group title="Chapters"><ol>{i.chapters.map((c) => (
          <li key={c.start}><button type="button" className="-mx-2 flex w-[calc(100%+16px)] gap-3 rounded-lg px-2 py-1.5 text-left hover:bg-hover" onClick={() => player.seek(c.start, true)}><span className="hint num w-11 shrink-0">{clock(c.start)}</span><span>{c.title}</span></button></li>
        ))}</ol></Group>
      )}
      {i.keywords.length > 0 && (
        <Group title="Topics"><div className="mt-2 flex flex-wrap gap-1.5">{i.keywords.map((k) => <button key={k.term} type="button" className="chip" onClick={() => setQuery(k.term)} title={`Show sentences with “${k.term}”`}>{k.term}</button>)}</div></Group>
      )}
      <p className="hint border-t border-line pt-4">These are sentences picked from the transcript, not rewritten ones. Check the recording before you rely on them.</p>
    </>
  )
}

function People({ rec, onSpeaker, onEnroll, onMerge, onRename }) {
  const stats = rec.insights?.stats
  const by = Object.fromEntries((stats?.speakers || []).map((s) => [s.speaker_id, s]))
  return (
    <>
      <p className="mb-5 flex gap-2.5 rounded-lg bg-warn-soft px-3 py-2.5 text-[13px] leading-snug"><ShieldAlert size={17} className="mt-px shrink-0 text-warn" />A voice match shows that two voices sound alike. It is not proof of who someone is.</p>
      {rec.speakers.map((s) => {
        const st = by[s.id]
        const tones = Object.entries(st?.tones || {}).filter(([k]) => k !== 'neutral').sort((a, b) => b[1] - a[1])
        return (
          <section key={s.id} className="border-t border-line py-4 first-of-type:border-0 first-of-type:pt-0">
            <div className="flex items-start gap-2.5">
              <span className="mt-1 h-9 w-1 shrink-0 rounded-full" style={{ background: voice(s.idx) }} />
              <div className="min-w-0 flex-1">
                <h3 className="truncate text-[16px]">{s.name}</h3>
                <p className="hint">
                  {s.state === 'matched' && <>Matches a registered voice, similarity {s.score?.toFixed(2)}</>}
                  {s.state === 'possible' && <>Might be {s.profile_name}, similarity {s.score?.toFixed(2)}</>}
                  {s.state === 'unknown' && 'Not a registered voice'}
                  {s.state === 'manual' && 'Named by you'}
                </p>
              </div>
              <Menu className="btn btn-bare btn-icon btn-sm" label={`Options for ${s.name}`} button={<MoreHorizontal size={17} />}>
                {(close) => (
                  <>
                    <button type="button" className="menu-item" onClick={() => { close(); onRename(s) }}>Rename</button>
                    {s.state !== 'matched' && s.can_enroll && <button type="button" className="menu-item" onClick={() => { close(); onEnroll(s) }}>Register this voice</button>}
                    {s.state === 'matched' && <button type="button" className="menu-item" onClick={() => { close(); onSpeaker(s.id, { reject: true }, 'Match removed') }}>This is not {s.name}</button>}
                    {rec.speakers.length > 1 && <><hr className="my-1 border-line" /><p className="hint px-2.5 py-1">Same person as</p></>}
                    {rec.speakers.filter((o) => o.id !== s.id).map((o) => <button key={o.id} type="button" className="menu-item" onClick={() => { close(); onMerge(s, o) }}><Dot idx={o.idx} />{o.name}</button>)}
                  </>
                )}
              </Menu>
            </div>
            {s.state === 'possible' && (
              <div className="mt-2.5 ml-3.5 flex gap-2">
                <button type="button" className="btn btn-line btn-sm" onClick={() => onSpeaker(s.id, { profile_id: s.profile_id }, `Named ${s.profile_name}`)}><Check size={14} />Yes, this is {s.profile_name}</button>
                <button type="button" className="btn btn-bare btn-sm" onClick={() => onSpeaker(s.id, { reject: true })}><X size={14} />No</button>
              </div>
            )}
            {st && (
              <div className="mt-3 ml-3.5">
                <div className="flex items-baseline justify-between text-[14px]"><span>{span(st.seconds)}</span><span className="num text-ink-2">{pct(st.share)} of the talking</span></div>
                <div className="mt-1 h-2 overflow-hidden rounded-r bg-sunk"><div className="h-full rounded-r" style={{ width: pct(st.share, 1), background: voice(s.idx) }} /></div>
                <p className="hint mt-2">{plural(st.words, 'word')}{st.wpm ? `, ${st.wpm} a minute` : ''}. {plural(st.turns, 'turn')}, the longest {span(st.longest)}.{st.questions > 0 && ` Asked ${plural(st.questions, 'question')}.`}{st.interruptions > 0 && ` Cut in ${plural(st.interruptions, 'time')}.`}{st.fillers > 0 && ` ${plural(st.fillers, 'filler word')}.`}</p>
                {tones.length > 0 && <p className="hint">Tone besides neutral: {tones.map(([k, n]) => `${k} in ${plural(n, 'sentence')}`).join(', ')}.</p>}
              </div>
            )}
          </section>
        )
      })}
      {stats && (
        <dl className="grid grid-cols-3 gap-3 border-t border-line pt-4 text-[14px]">
          <div><dt className="hint">Speech</dt><dd className="num">{span(stats.speech_seconds)}</dd></div>
          <div><dt className="hint">Silence</dt><dd className="num">{span(stats.silence_seconds)}</dd></div>
          <div><dt className="hint">At once</dt><dd className="num">{span(stats.overlap_seconds)}</dd></div>
        </dl>
      )}
    </>
  )
}

function Accuracy({ rec }) {
  const [text, setText] = useState('')
  const [rttm, setRttm] = useState('')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const conf = rec.insights?.stats.confidence
  const run = async () => {
    setBusy(true); setError('')
    try { setResult(await post(`/recordings/${rec.id}/evaluate`, { text: text || null, rttm: rttm || null })) }
    catch (e) { setError(e.message); setResult(null) }
    setBusy(false)
  }
  const fill = async () => {
    try { const r = await get('/recordings/demo/reference'); setText(r.text); setRttm(r.rttm) } catch (e) { setError(e.message) }
  }
  return (
    <>
      {conf != null && <p className="mb-5 text-[14px]">On average Whisper was <b className="num">{pct(conf)}</b> sure of each word. That is its own estimate. To measure real accuracy, compare with a transcript you know is correct.</p>}
      <div className="space-y-4">
        <Field label="Correct transcript">{(id) => <textarea id={id} className="field" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste the exact words, without names or times" />}</Field>
        <Field label="Correct speaker turns (optional)" hint="Standard RTTM lines, used to score who spoke when.">{(id) => <textarea id={id} className="field font-mono !text-[12px]" rows={3} value={rttm} onChange={(e) => setRttm(e.target.value)} placeholder="SPEAKER meeting 1 0.50 3.20 <NA> <NA> Asha <NA> <NA>" />}</Field>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-main" onClick={run} disabled={busy || (!text.trim() && !rttm.trim())}>{busy && <Spinner />}Measure accuracy</button>
          {rec.kind === 'demo' && <button type="button" className="btn btn-line" onClick={fill}>Fill in the sample's answers</button>}
        </div>
        {error && <Failure>{error}</Failure>}
      </div>
      {result?.words && (
        <section className="mt-6 border-t border-line pt-5">
          <h3 className="text-[15px]">Words</h3>
          <p className="mt-1"><span className="num text-[30px] font-[680] tracking-tight">{pct(result.words.wer, 1)}</span> <span className="text-ink-2">word error rate</span></p>
          <p className="hint">{plural(result.words.reference_words, 'word')} checked: {result.words.substitutions} wrong, {result.words.deletions} missing, {result.words.insertions} added.</p>
          <Diff ops={result.words.diff} />
        </section>
      )}
      {result?.speakers && (
        <section className="mt-6 border-t border-line pt-5">
          <h3 className="text-[15px]">Speakers</h3>
          <p className="mt-1"><span className="num text-[30px] font-[680] tracking-tight">{pct(result.speakers.der, 1)}</span> <span className="text-ink-2">diarization error rate</span></p>
          <p className="hint">Found {result.speakers.found_speakers} of {plural(result.speakers.reference_speakers, 'speaker')}. {pct(result.speakers.missed, 1)} missed, {pct(result.speakers.false_alarm, 1)} false alarm, {pct(result.speakers.confusion, 1)} given to the wrong person. Scored with a {result.speakers.collar} second tolerance at each boundary.</p>
        </section>
      )}
    </>
  )
}

function Diff({ ops }) {
  const wrong = ops.filter((o) => o.op !== 'equal').length
  if (!wrong) return <p className="mt-3 text-[14px]">Every word matches.</p>
  return (
    <p className="mt-3 max-h-[260px] overflow-auto rounded-lg bg-page p-3 font-speech text-[14px] leading-relaxed">
      {ops.slice(0, 3000).map((o, i) => o.op === 'equal' ? <span key={i}>{o.ref} </span>
        : <span key={i}>{o.ref && <del className="rounded bg-red-soft px-0.5" title="In the correct transcript">{o.ref}</del>}{o.hyp && <ins className="rounded bg-good-soft px-0.5 no-underline" title="What was recognised">{o.hyp}</ins>} </span>)}
    </p>
  )
}

function Details({ rec }) {
  const a = rec.audio || {}, o = rec.options || {}
  const label = Object.fromEntries(rec.stage_list.map((s) => [s.key, s.label]))
  const total = rec.stages.reduce((n, s) => n + s.seconds, 0)
  const model = { tiny: 'Whisper tiny', base: 'Whisper base', small: 'Whisper small', turbo: 'Whisper large v3 turbo' }[o.model]
  const rows = [
    ['Length', span(rec.duration)],
    ['Language', `${rec.language_name || rec.language}${o.language === 'auto' ? `, detected with ${pct(rec.language_prob)} certainty` : ''}`],
    ['Speech model', model],
    ['Consent', rec.kind === 'demo' ? 'Not needed, the voices are computer-made' : rec.consent_at ? `Confirmed on ${new Date(rec.consent_at).toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' })}` : 'Not recorded, added before it was asked for'],
    ['Original audio', [a.codec?.toUpperCase(), a.sample_rate && `${a.sample_rate / 1000} kHz`, a.channels === 1 ? 'mono' : a.channels === 2 ? 'stereo' : a.channels && 'multichannel'].filter(Boolean).join(', ')],
    ['Background noise', a.snr == null ? '' : `${a.snr >= 25 ? 'Low' : a.snr >= 12 ? 'Moderate' : 'High'} (speech is ${Math.round(a.snr)} dB above it)`],
    ['Noise reduction', a.denoised_for_asr ? 'Used for speech recognition' : 'Only for listening; speech recognition was better off without it'],
  ]
  return (
    <>
      <dl className="space-y-2.5 text-[14px]">{rows.filter((r) => r[1]).map(([k, v]) => <div key={k} className="grid grid-cols-[128px_1fr] gap-3"><dt className="text-ink-3">{k}</dt><dd>{v}</dd></div>)}</dl>
      <h3 className="mt-6 mb-2 text-[15px]">Processing time</h3>
      <dl className="space-y-1.5 text-[14px]">
        {rec.stages.map((s) => <div key={s.key} className="flex justify-between gap-3"><dt className="text-ink-2">{label[s.key] || s.key}</dt><dd className="num">{s.seconds < 0.05 ? 'under 0.1' : s.seconds.toFixed(1)} s</dd></div>)}
        <div className="flex justify-between gap-3 border-t border-line pt-1.5 font-[620]"><dt>Total</dt><dd className="num">{span(total)}</dd></div>
      </dl>
      {total > 0 && <p className="hint mt-2">{rec.duration > total ? `${(rec.duration / total).toFixed(1)}× faster than listening to it.` : 'A smaller speech model would be faster.'}</p>}
    </>
  )
}
