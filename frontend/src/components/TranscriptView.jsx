const SPEAKER_COLORS = [
  "text-indigo-300", "text-emerald-300", "text-amber-300",
  "text-rose-300",   "text-sky-300",
]

const EMOTION_EMOJI = {
  neutral: "😐", happy: "😊", sad: "😢",
  angry: "😠", fearful: "😨", surprised: "😲",
  unknown: "❓",
}

function formatTime(sec) {
  const m = Math.floor(sec / 60)
  const s = (sec % 60).toFixed(1).padStart(4, "0")
  return `${m}:${s}`
}

export default function TranscriptView({ segments = [] }) {
  if (!segments.length) return null

  const speakers = [...new Set(segments.map(s => s.speaker))].sort()
  const speakerColor = Object.fromEntries(
    speakers.map((sp, i) => [sp, SPEAKER_COLORS[i % SPEAKER_COLORS.length]])
  )

  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-medium text-white">Transcript</h2>
        <span className="text-xs text-gray-500">{segments.length} segments</span>
      </div>

      <div className="space-y-3 max-h-96 overflow-y-auto pr-1 scrollbar-thin">
        {segments.map((seg, i) => (
          <div key={i} className="flex gap-3 group">
            {/* Timestamp */}
            <div className="flex-shrink-0 pt-0.5">
              <span className="text-xs font-mono text-gray-600 group-hover:text-gray-400 transition-colors">
                {formatTime(seg.start)}
              </span>
            </div>

            {/* Content */}
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 mb-1">
                <span className={`text-xs font-medium ${speakerColor[seg.speaker] || "text-gray-400"}`}>
                  {seg.speaker}
                </span>
                {seg.emotion && seg.emotion !== "unknown" && (
                  <span className="text-xs text-gray-500">
                    {EMOTION_EMOJI[seg.emotion] || ""} {seg.emotion}
                    {seg.emotion_confidence > 0 && (
                      <span className="text-gray-600"> {(seg.emotion_confidence * 100).toFixed(0)}%</span>
                    )}
                  </span>
                )}
              </div>
              <p className="text-sm text-gray-300 leading-relaxed">{seg.text}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
