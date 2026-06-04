const EMOTION_COLORS = {
  neutral:   { bar: "#6b7280", bg: "bg-gray-500",   text: "text-gray-400" },
  happy:     { bar: "#10b981", bg: "bg-emerald-500", text: "text-emerald-400" },
  sad:       { bar: "#3b82f6", bg: "bg-blue-500",    text: "text-blue-400" },
  angry:     { bar: "#ef4444", bg: "bg-red-500",     text: "text-red-400" },
  fearful:   { bar: "#d946ef", bg: "bg-fuchsia-500", text: "text-fuchsia-400" },
  surprised: { bar: "#f59e0b", bg: "bg-amber-500",   text: "text-amber-400" },
  disgusted: { bar: "#84cc16", bg: "bg-lime-500",    text: "text-lime-400" },
  unknown:   { bar: "#374151", bg: "bg-gray-700",    text: "text-gray-600" },
}

const EMOTION_EMOJI = {
  neutral: "😐", happy: "😊", sad: "😢",
  angry: "😠", fearful: "😨", surprised: "😲",
  disgusted: "🤢", unknown: "❓",
}

export default function EmotionChart({ distribution = {} }) {
  const entries = Object.entries(distribution)
    .filter(([, v]) => v > 0)
    .sort(([, a], [, b]) => b - a)

  const total = entries.reduce((s, [, v]) => s + v, 0)
  if (!entries.length) return null

  const max = entries[0][1]

  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-medium text-white">Emotion Distribution</h2>
        <span className="text-xs text-gray-500">{total} segments</span>
      </div>

      <div className="space-y-2.5">
        {entries.map(([emotion, count]) => {
          const pct = ((count / total) * 100).toFixed(1)
          const barPct = ((count / max) * 100).toFixed(1)
          const color = EMOTION_COLORS[emotion] || EMOTION_COLORS.unknown
          return (
            <div key={emotion} className="flex items-center gap-3">
              <span className="text-base w-6 flex-shrink-0">{EMOTION_EMOJI[emotion] || "❓"}</span>
              <div className="w-20 flex-shrink-0">
                <span className="text-xs text-gray-400 capitalize">{emotion}</span>
              </div>
              <div className="flex-1 h-4 bg-surface rounded overflow-hidden">
                <div
                  className="h-full rounded transition-all duration-700"
                  style={{ width: `${barPct}%`, backgroundColor: color.bar }}
                />
              </div>
              <div className="w-16 text-right flex-shrink-0">
                <span className="text-xs text-gray-400">{count} <span className="text-gray-600">({pct}%)</span></span>
              </div>
            </div>
          )
        })}
      </div>

      {/* Dominant emotion callout */}
      {entries.length > 0 && (
        <div className="mt-4 pt-4 border-t border-border">
          <p className="text-xs text-gray-500">
            Dominant emotion:&nbsp;
            <span className={`font-medium capitalize ${(EMOTION_COLORS[entries[0][0]] || EMOTION_COLORS.unknown).text}`}>
              {EMOTION_EMOJI[entries[0][0]]} {entries[0][0]}
            </span>
            &nbsp;({((entries[0][1] / total) * 100).toFixed(1)}% of segments)
          </p>
        </div>
      )}
    </div>
  )
}
