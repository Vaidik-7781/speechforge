const STAGES = [
  { key: "acquire",    label: "Audio Acquisition",     tool: "yt-dlp + FFmpeg" },
  { key: "preprocess", label: "Preprocessing",         tool: "librosa · soundfile · torchaudio" },
  { key: "transcribe", label: "Whisper ASR",           tool: "openai-whisper · multilingual" },
  { key: "diarize",    label: "Speaker Diarization",   tool: "pyannote.audio → RTTM" },
  { key: "emotion",    label: "Emotion Tagging",       tool: "wav2vec2 · HuggingFace" },
  { key: "export",     label: "Export Outputs",        tool: "JSON · RTTM · CSV" },
]

const statusColor = {
  done:    "text-emerald-400 bg-emerald-400/10",
  running: "text-indigo-400 bg-indigo-400/10 animate-pulse",
  pending: "text-gray-500 bg-gray-700/30",
  failed:  "text-red-400 bg-red-400/10",
}

const statusIcon = { done: "✓", running: "⟳", pending: "○", failed: "✗" }

export default function PipelineStatus({ job }) {
  if (!job) return null

  const completed = job.completed_stages || []
  const currentStage = job.current_stage || ""
  const progress = job.progress || 0

  const getStatus = (stageKey) => {
    if (completed.includes(stageKey)) return "done"
    if (job.status === "failed" && job.current_stage === stageKey) return "failed"
    if (job.status === "running") {
      const idx = STAGES.findIndex(s => s.key === stageKey)
      const doneIdx = completed.length
      if (idx === doneIdx) return "running"
    }
    return "pending"
  }

  const overallStatus = {
    queued:  { label: "Queued",     color: "text-gray-400" },
    running: { label: "Running",    color: "text-indigo-400" },
    done:    { label: "Complete",   color: "text-emerald-400" },
    failed:  { label: "Failed",     color: "text-red-400" },
  }[job.status] || { label: job.status, color: "text-gray-400" }

  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h2 className="text-sm font-medium text-white">Pipeline</h2>
          <p className="text-xs text-gray-500 mt-0.5">job {job.job_id}</p>
        </div>
        <span className={`text-xs font-medium ${overallStatus.color}`}>{overallStatus.label}</span>
      </div>

      <div className="space-y-1 mb-4">
        {STAGES.map(stage => {
          const st = getStatus(stage.key)
          return (
            <div key={stage.key} className="flex items-center gap-3 py-1.5">
              <span className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 ${statusColor[st]}`}>
                {statusIcon[st]}
              </span>
              <div className="flex-1 min-w-0">
                <p className={`text-sm ${st === "pending" ? "text-gray-500" : "text-white"}`}>{stage.label}</p>
                <p className="text-xs text-gray-600 truncate">{stage.tool}</p>
              </div>
              {st === "done" && <span className="text-xs text-emerald-500">done</span>}
              {st === "running" && <span className="text-xs text-indigo-400 animate-pulse">running…</span>}
            </div>
          )
        })}
      </div>

      <div>
        <div className="flex justify-between text-xs text-gray-500 mb-1">
          <span>{currentStage || "Waiting…"}</span>
          <span>{progress}%</span>
        </div>
        <div className="w-full h-1.5 bg-surface rounded-full overflow-hidden">
          <div
            className="h-full bg-indigo-500 rounded-full transition-all duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>

      {job.error && (
        <div className="mt-3 p-3 bg-red-900/20 border border-red-800 rounded-lg">
          <p className="text-xs text-red-400 font-medium">Error in stage: {job.current_stage}</p>
          <p className="text-xs text-red-300 mt-1 font-mono break-all">{job.error}</p>
        </div>
      )}
    </div>
  )
}
