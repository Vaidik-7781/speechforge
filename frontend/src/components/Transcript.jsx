import { MoreHorizontal, Pencil, Search, Star, X } from 'lucide-react'
import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { clock, plural, voice } from '../lib'
import { sentenceAt, useTime } from './player'
import { Dot, Menu } from './ui'

const TONE_TEXT = { happy: 'sounds happy', sad: 'sounds sad', angry: 'sounds angry', surprised: 'sounds surprised', fearful: 'sounds afraid', disgusted: 'sounds disgusted' }

export default function Transcript({ rec, player, query, setQuery, onPatch, onSplit, onNote }) {
  const { segments, speakers } = rec
  const [who, setWho] = useState(null)
  const [starred, setStarred] = useState(false)
  const [unsure, setUnsure] = useState(false)
  const [follow, setFollow] = useState(true)
  const [editing, setEditing] = useState(null)
  const list = useRef(null)
  const active = useTime(player, (t) => sentenceAt(segments, t))
  const activeId = segments[active]?.id
  const q = query.trim().toLowerCase()
  const hasStars = segments.some((s) => s.starred)

  const blocks = useMemo(() => {
    const out = []
    for (const s of segments) {
      if (who && s.speaker_id !== who) continue
      if (starred && !s.starred) continue
      if (q && !`${s.text} ${s.translation || ''} ${s.note || ''}`.toLowerCase().includes(q)) continue
      const last = out.at(-1)
      if (last && last.speaker_id === s.speaker_id && s.start - last.rows.at(-1).end < 12 && last.rows.length < 14) last.rows.push(s)
      else out.push({ id: s.id, speaker_id: s.speaker_id, rows: [s] })
    }
    return out
  }, [segments, who, starred, q])
  const shown = blocks.reduce((n, b) => n + b.rows.length, 0)
  const byId = useMemo(() => Object.fromEntries(speakers.map((s) => [s.id, s])), [speakers])

  // Keep the current sentence in view, but stop as soon as the reader scrolls on their own.
  useEffect(() => {
    if (!follow || !player.playing || !activeId || editing) return
    const el = document.getElementById(`s-${activeId}`)
    if (!el) return
    const r = el.getBoundingClientRect()
    if (r.top < 260 || r.bottom > window.innerHeight - 90) window.scrollTo({ top: window.scrollY + r.top - 320, behavior: 'smooth' })
  }, [activeId, follow, player.playing, editing])
  useEffect(() => {
    const stop = () => player.playing && setFollow(false)
    window.addEventListener('wheel', stop, { passive: true })
    window.addEventListener('touchmove', stop, { passive: true })
    return () => { window.removeEventListener('wheel', stop); window.removeEventListener('touchmove', stop) }
  }, [player.playing])
  useEffect(() => { if (!player.playing) setFollow(true) }, [player.playing])

  return (
    <section aria-label="Transcript">
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[180px] flex-1 sm:max-w-[260px]">
          <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" aria-hidden="true" />
          <input className="field !min-h-[32px] !py-1 pr-8 pl-8 text-[14px]" placeholder="Find in transcript" aria-label="Find in transcript" value={query} onChange={(e) => setQuery(e.target.value)} />
          {query && <button type="button" className="absolute top-1/2 right-2 -translate-y-1/2 text-ink-3" onClick={() => setQuery('')} aria-label="Clear"><X size={15} /></button>}
        </div>
        {speakers.length > 1 && speakers.map((s) => (
          <button key={s.id} type="button" className="chip" aria-pressed={who === s.id} onClick={() => setWho(who === s.id ? null : s.id)}><Dot idx={s.idx} />{s.name}</button>
        ))}
        {hasStars && <button type="button" className="chip" aria-pressed={starred} onClick={() => setStarred(!starred)}><Star size={13} />Starred</button>}
        <button type="button" className="chip" aria-pressed={unsure} onClick={() => setUnsure(!unsure)} title="Underline words the model was not sure about">Unsure words</button>
      </div>
      {(q || who || starred) && <p className="hint mb-4" role="status">{shown ? `${plural(shown, 'sentence')} shown` : 'No sentence matches.'}</p>}

      <div ref={list}>
        {blocks.map((b) => {
          const sp = byId[b.speaker_id]
          if (!sp) return null
          return (
            <article key={b.id} className="block-lazy mb-6" style={{ '--who': voice(sp.idx) }}>
              <header className="mb-1 flex items-center gap-2.5">
                <span className="h-4 w-1 rounded-full" style={{ background: 'var(--who)' }} />
                <h3 className="text-[15px] font-[650] tracking-normal">{sp.name}</h3>
                <button type="button" className="hint num hover:text-ink" onClick={() => player.seek(b.rows[0].start, true)}>{clock(b.rows[0].start)}</button>
              </header>
              {b.rows.map((s) => (
                <Sentence key={s.id} s={s} speakers={speakers} player={player} active={s.id === activeId} q={q} unsure={unsure}
                  editing={editing === s.id} setEditing={setEditing} onPatch={onPatch} onSplit={onSplit} onNote={onNote} />
              ))}
            </article>
          )
        })}
      </div>
      {player.playing && !follow && (
        <button type="button" className="btn btn-main fixed bottom-20 left-1/2 z-30 -translate-x-1/2 shadow-lg" onClick={() => setFollow(true)}>Follow along</button>
      )}
    </section>
  )
}

const Sentence = memo(function Sentence({ s, speakers, player, active, q, unsure, editing, setEditing, onPatch, onSplit, onNote }) {
  if (editing) return <Editor s={s} onCancel={() => setEditing(null)} onSave={(text) => { setEditing(null); if (text !== s.text) onPatch(s.id, { text }, 'Text saved') }} />
  return (
    <div id={`s-${s.id}`} className={`sentence relative -mx-3 rounded-lg px-3 py-0.5 ${active ? 'on bg-hover' : ''}`}>
      <div className="pr-8 pl-[14px]">
        <p className="speech" dir="auto">
          {q ? <Marked s={s} q={q} player={player} /> : active ? <LiveWords s={s} player={player} unsure={unsure} /> : <Words s={s} player={player} unsure={unsure} now={-1} />}
        </p>
        {s.translation && <p className="text-[14px] leading-snug text-ink-2">{s.translation}</p>}
        {s.note && <p className="mt-1 border-l-2 border-line-2 pl-2.5 text-[14px] text-ink-2">{s.note}</p>}
        {(s.overlap || TONE_TEXT[s.tone] || s.edited) && (
          <p className="hint flex flex-wrap gap-x-3">
            {TONE_TEXT[s.tone] && <span title={`Tone estimate, ${Math.round(s.tone_score * 100)}% sure`}>{TONE_TEXT[s.tone]}</span>}
            {s.overlap && <span>people talking at once</span>}
            {s.edited && <span>edited</span>}
          </p>
        )}
      </div>
      <div className={`tools absolute top-0.5 right-1 flex rounded-lg pl-4 ${s.starred ? '' : 'row-tools'}`}>
        <span className="row-tools flex">
          <button type="button" className="btn btn-bare btn-icon btn-sm" onClick={() => setEditing(s.id)} aria-label="Correct the text" title="Correct the text"><Pencil size={15} /></button>
          <Menu className="btn btn-bare btn-icon btn-sm" label="More" button={<MoreHorizontal size={16} />}>
            {(close) => (
              <>
                {speakers.length > 1 && <p className="hint px-2.5 pt-1.5 pb-1">Said by</p>}
                {speakers.length > 1 && speakers.map((p) => (
                  <button key={p.id} type="button" className="menu-item" onClick={() => { close(); if (p.id !== s.speaker_id) onPatch(s.id, { speaker_id: p.id }, `Moved to ${p.name}`) }}>
                    <Dot idx={p.idx} /><span className="flex-1 truncate">{p.name}</span>{p.id === s.speaker_id && <span className="hint">now</span>}
                  </button>
                ))}
                {speakers.length > 1 && <hr className="my-1 border-line" />}
                {s.words.length > 1 && <button type="button" className="menu-item" onClick={() => { close(); onSplit(s) }}>Split sentence</button>}
                <button type="button" className="menu-item" onClick={() => { close(); onNote(s) }}>{s.note ? 'Edit note' : 'Add note'}</button>
                <button type="button" className="menu-item" onClick={() => { close(); navigator.clipboard?.writeText(`[${clock(s.start)}] ${s.speaker}: ${s.text}`) }}>Copy with name and time</button>
              </>
            )}
          </Menu>
        </span>
        <button type="button" className={`btn btn-bare btn-icon btn-sm`} aria-pressed={s.starred} onClick={() => onPatch(s.id, { starred: !s.starred })}
          aria-label={s.starred ? 'Remove star' : 'Star this sentence'} title={s.starred ? 'Remove star' : 'Star this sentence'}><Star size={15} className={s.starred ? 'fill-[var(--warn)] text-warn' : ''} /></button>
      </div>
    </div>
  )
})

function LiveWords({ s, player, unsure }) {
  const now = useTime(player, (t) => {
    let i = -1
    for (let k = 0; k < s.words.length && s.words[k][1] <= t + 0.03; k++) i = k
    return i
  })
  return <Words s={s} player={player} unsure={unsure} now={now} />
}

const JOINED = /[\u3040-\u30ff\u4e00-\u9fff\u0e00-\u0e7f]/
const Words = memo(function Words({ s, player, unsure, now }) {
  const gap = JOINED.test(s.text) ? '' : ' '
  return s.words.map((w, i) => (
    <span key={i}>
      <span className={`word ${i === now ? 'now' : ''} ${unsure && w[3] < 0.6 ? 'unsure' : ''}`} onClick={() => !window.getSelection()?.toString() && player.seek(w[1], true)}>{w[0]}</span>
      {gap}
    </span>
  ))
})

function Marked({ s, q, player }) {
  const parts = []
  const low = s.text.toLowerCase()
  let at = 0
  for (let i = low.indexOf(q); i >= 0; i = low.indexOf(q, i + q.length)) {
    parts.push(s.text.slice(at, i), <mark key={i}>{s.text.slice(i, i + q.length)}</mark>)
    at = i + q.length
  }
  parts.push(s.text.slice(at))
  return <span className="cursor-pointer" onClick={() => player.seek(s.start, true)}>{parts}</span>
}

function Editor({ s, onSave, onCancel }) {
  const [text, setText] = useState(s.text)
  const ref = useRef(null)
  useEffect(() => { ref.current.focus(); ref.current.setSelectionRange(s.text.length, s.text.length) }, [s.text])
  const save = () => text.trim() ? onSave(text.replace(/\s+/g, ' ').trim()) : onCancel()
  return (
    <div className="my-1">
      <textarea ref={ref} className="field speech" dir="auto" rows={Math.max(2, Math.ceil(text.length / 70))} value={text} aria-label="Correct the text" onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); save() } if (e.key === 'Escape') onCancel() }} />
      <div className="mt-2 flex items-center gap-2">
        <button type="button" className="btn btn-main btn-sm" onClick={save}>Save text</button>
        <button type="button" className="btn btn-bare btn-sm" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}
