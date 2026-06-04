const SPEAKER_COLORS = [
  { bg: "bg-indigo-500",  hex: "#6366f1", text: "text-indigo-300" },
  { bg: "bg-emerald-500", hex: "#10b981", text: "text-emerald-300" },
  { bg: "bg-amber-500",   hex: "#f59e0b", text: "text-amber-300" },
  { bg: "bg-rose-500",    hex: "#f43f5e", text: "text-rose-300" },
  { bg: "bg-sky-500",     hex: "#0ea5e9", text: "text-sky-300" },
]

export default function DiarizationView({ segments = [], duration = 0 }) {
  if (!segments.length) return null

  const speakers = [...new Set(segments.map(s => s.speaker))].sort()
  const speakerIdx = Object.fromEntries(speakers.map((sp, i) => [sp, i]))

  const totalBySpk = speakers.reduce((acc, sp) => {
    acc[sp] = segments.filter(s => s.speaker === sp).reduce((sum, s) => sum + (s.end - s.start), 0)
    return acc
  }, {})

  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-medium text-white">Speaker Diarization</h2>
        <div className="flex gap-3">
          <span className="text-xs text-gray-500">{speakers.length} speakers</span>
          <span className="text-xs text-gray-500">{duration.toFixed(1)}s audio</span>
        </div>
      </div>

      {/* Timeline rows per speaker */}
      <div className="space-y-3 mb-4">
        {speakers.map(sp => {
          const color = SPEAKER_COLORS[speakerIdx[sp] % SPEAKER_COLORS.length]
          const spSegs = segments.filter(s => s.speaker === sp)

          return (
            <div key={sp} className="flex items-center gap-3">
              <div className="w-24 flex-shrink-0">
                <p className={`text-xs font-medium ${color.text}`}>{sp}</p>
                <p className="text-xs text-gray-600">{totalBySpk[sp].toFixed(1)}s</p>
              </div>
              <div className="flex-1 h-6 bg-surface rounded relative overflow-hidden">
                {spSegs.map((seg, i) => {
                  const left  = duration > 0 ? (seg.start / duration) * 100 : 0
                  const width = duration > 0 ? ((seg.end - seg.start) / duration) * 100 : 0
                  return (
                    <div
                      key={i}
                      title={`${seg.start.toFixed(2)}s – ${seg.end.toFixed(2)}s`}
                      className="absolute top-0 h-full rounded-sm opacity-80 hover:opacity-100 transition-opacity cursor-pointer"
                      style={{ left: `${left}%`, width: `${Math.max(width, 0.5)}%`, backgroundColor: color.hex }}
                    />
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>

      {/* Time axis */}
      <div className="flex justify-between text-xs text-gray-600 ml-[108px]">
        {[0, 0.25, 0.5, 0.75, 1].map(pct => (
          <span key={pct}>{(duration * pct).toFixed(0)}s</span>
        ))}
      </div>

      {/* Speaker legend with share */}
      <div className="mt-4 pt-4 border-t border-border flex flex-wrap gap-3">
        {speakers.map(sp => {
          const color = SPEAKER_COLORS[speakerIdx[sp] % SPEAKER_COLORS.length]
          const pct = duration > 0 ? ((totalBySpk[sp] / duration) * 100).toFixed(1) : 0
          return (
            <div key={sp} className="flex items-center gap-2">
              <span className={`w-2.5 h-2.5 rounded-sm flex-shrink-0`} style={{ backgroundColor: color.hex }} />
              <span className="text-xs text-gray-400">{sp} — {pct}%</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}
