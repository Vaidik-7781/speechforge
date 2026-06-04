import { useState } from "react"

const EXPORTS = [
  {
    fmt: "json",
    label: "annotations.json",
    desc: "Full merged annotations — transcript + speaker + emotion per segment",
    icon: "{ }",
    color: "text-indigo-400 border-indigo-800 bg-indigo-900/20",
  },
  {
    fmt: "rttm",
    label: "diarization.rttm",
    desc: "Standard RTTM format for ASR/TTS training pipelines",
    icon: "◈",
    color: "text-emerald-400 border-emerald-800 bg-emerald-900/20",
  },
  {
    fmt: "csv",
    label: "summary.csv",
    desc: "Tabular: start, end, speaker, text, emotion, confidence",
    icon: "≡",
    color: "text-amber-400 border-amber-800 bg-amber-900/20",
  },
]

export default function ExportPanel({ jobId, isDone }) {
  const [downloading, setDownloading] = useState({})
  const [errors, setErrors] = useState({})

  const handleDownload = async (fmt) => {
    setDownloading(d => ({ ...d, [fmt]: true }))
    setErrors(e => ({ ...e, [fmt]: null }))
    try {
      const res = await fetch(`http://localhost:8000/jobs/${jobId}/export/${fmt}`)
      if (!res.ok) throw new Error(`Server returned ${res.status}`)
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = `speechforge_${jobId}_${fmt === "json" ? "annotations.json" : fmt === "rttm" ? "diarization.rttm" : "summary.csv"}`
      document.body.appendChild(a)
      a.click()
      URL.revokeObjectURL(url)
      document.body.removeChild(a)
    } catch (e) {
      setErrors(err => ({ ...err, [fmt]: e.message }))
    } finally {
      setDownloading(d => ({ ...d, [fmt]: false }))
    }
  }

  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <h2 className="text-sm font-medium text-white mb-1">Export Outputs</h2>
      <p className="text-xs text-gray-500 mb-4">
        {isDone ? "Pipeline complete — all outputs ready." : "Outputs available once pipeline finishes."}
      </p>

      <div className="space-y-3">
        {EXPORTS.map(({ fmt, label, desc, icon, color }) => (
          <div key={fmt} className={`flex items-center gap-3 p-3 border rounded-lg ${isDone ? color : "border-border bg-surface opacity-50"}`}>
            <span className="text-lg font-mono w-8 text-center flex-shrink-0">{icon}</span>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-white font-mono">{label}</p>
              <p className="text-xs text-gray-500 mt-0.5 truncate">{desc}</p>
              {errors[fmt] && <p className="text-xs text-red-400 mt-1">{errors[fmt]}</p>}
            </div>
            <button
              onClick={() => handleDownload(fmt)}
              disabled={!isDone || downloading[fmt]}
              className="flex-shrink-0 px-3 py-1.5 text-xs font-medium bg-white/10 hover:bg-white/20 disabled:opacity-40 disabled:cursor-not-allowed text-white rounded-md transition-colors"
            >
              {downloading[fmt] ? "…" : "↓ Download"}
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}
