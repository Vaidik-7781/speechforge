import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { get } from '../api'
import { Dot, Failure, Select, Spinner } from '../components/ui'
import { clock, plural, when } from '../lib'

export default function SearchPage() {
  const [params, setParams] = useSearchParams()
  const q = params.get('q') || '', speaker = params.get('speaker') || ''
  const [names, setNames] = useState([])
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { get('/stats').then((s) => setNames(s.speaker_names)).catch(() => {}) }, [])
  useEffect(() => {
    document.title = `${q || 'Search'}, SpeechForge`
    const c = new AbortController()
    setData(null); setError('')
    get(`/search?q=${encodeURIComponent(q)}&speaker=${encodeURIComponent(speaker)}&limit=200`, { signal: c.signal }).then(setData).catch((e) => e.name !== 'AbortError' && setError(e.message))
    return () => c.abort()
  }, [q, speaker])

  const groups = []
  for (const r of data?.results || []) {
    let g = groups.find((x) => x.id === r.recording_id)
    if (!g) groups.push((g = { id: r.recording_id, title: r.title, at: r.created_at, hits: [] }))
    g.hits.push(r)
  }
  groups.forEach((g) => g.hits.sort((a, b) => a.start - b.start))
  return (
    <div className="max-w-[820px]">
      <h1 className="text-[27px]">{q ? <>Results for “{q}”</> : speaker ? `Everything ${speaker} said` : 'Search'}</h1>
      <div className="mt-3 mb-7 flex flex-wrap items-center gap-4">
        {names.length > 0 && <Select label="Said by" className="w-[210px]" value={speaker} onChange={(v) => setParams({ ...(q && { q }), ...(v && { speaker: v }) })} options={[{ value: '', label: 'Said by anyone' }, ...names.map((n) => ({ value: n, label: `Said by ${n}` }))]} />}
        {data && (q || speaker) && <p className="hint" role="status">{data.total ? `${plural(data.total, 'sentence')} in ${plural(groups.length, 'recording')}${data.total > data.results.length ? `, showing the best ${data.results.length}` : ''}` : ''}</p>}
      </div>
      {error && <Failure>{error}</Failure>}
      {!data && !error && <Spinner size={22} />}
      {data && !data.total && <p className="text-ink-2">{q || speaker ? 'Nobody said that in your recordings. Try fewer words, or a different form of the word.' : 'Type a word or a phrase in the search box. Put quotes around words that must appear together.'}</p>}
      {groups.map((g) => (
        <section key={g.id} className="mb-8">
          <h2 className="mb-1.5 flex items-baseline gap-3 text-[17px]"><Link to={`/r/${g.id}`} className="link">{g.title}</Link><span className="hint font-normal tracking-normal">{when(g.at)}</span></h2>
          <ul className="panel divide-y divide-line">
            {g.hits.map((h) => (
              <li key={h.segment_id}>
                <Link to={`/r/${g.id}?t=${h.start}`} className="flex gap-4 px-4 py-3 hover:bg-hover">
                  <span className="hint num w-12 shrink-0 pt-0.5">{clock(h.start)}</span>
                  <span className="min-w-0"><span className="flex items-center gap-1.5 text-[13px] font-[600]"><Dot idx={h.speaker_idx} size={8} />{h.speaker}</span><span className="speech !text-[16px] !leading-snug" dir="auto"><Snippet text={h.snippet} /></span></span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

const Snippet = ({ text }) => text.split(/(\x02[^\x03]*\x03)/).map((p, i) => p[0] === '\x02' ? <mark key={i}>{p.slice(1, -1)}</mark> : p)
