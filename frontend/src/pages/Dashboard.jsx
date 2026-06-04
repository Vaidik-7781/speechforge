import { useState } from "react"
import JobSubmit from "../components/JobSubmit"
import { useJobList } from "../hooks/useJob"

const STATUS_STYLE = {
  queued:  "text-gray-400 bg-gray-800",
  running: "text-indigo-300 bg-indigo-900/40",
  done:    "text-emerald-300 bg-emerald-900/40",
  failed:  "text-red-300 bg-red-900/40",
}

function timeAgo(iso) {
  if (!iso) return ""
  const diff = (Date.now() - new Date(iso)) / 1000
  if (diff < 60) return `${Math.floor(diff)}s ago`
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  return `${Math.floor(diff / 3600)}h ago`
}

export default function Dashboard({ onJobSelect }) {
  const { jobs, loading } = useJobList()
  const [createdId, setCreatedId] = useState(null)

  const handleCreated = (id) => {
    setCreatedId(id)
    setTimeout(() => onJobSelect(id), 600)
  }

  return (
    <div className="min-h-screen bg-surface text-white">
      <div className="max-w-4xl mx-auto px-4 py-8">

        {/* Header */}
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">🎙️ SpeechForge</h1>
            <p className="text-sm text-gray-500 mt-1">Speech data annotation pipeline · yt-dlp · FFmpeg · Whisper · pyannote · wav2vec2</p>
          </div>
          <div className="flex gap-2 items-center">
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
            <span className="text-xs text-gray-500">API live</span>
          </div>
        </div>

        {/* Submit */}
        <div className="mb-8">
          <JobSubmit onJobCreated={handleCreated} />
        </div>

        {/* Job list */}
        <div>
          <h2 className="text-sm font-medium text-gray-400 mb-3">Recent Jobs</h2>

          {loading && (
            <div className="text-center py-12 text-gray-600 text-sm">Loading jobs…</div>
          )}

          {!loading && jobs.length === 0 && (
            <div className="text-center py-12 bg-card border border-border rounded-xl">
              <p className="text-gray-500 text-sm">No jobs yet. Submit a URL above to get started.</p>
            </div>
          )}

          {!loading && jobs.length > 0 && (
            <div className="space-y-2">
              {jobs.map(job => (
                <button
                  key={job.job_id}
                  onClick={() => onJobSelect(job.job_id)}
                  className="w-full text-left bg-card border border-border hover:border-indigo-700 rounded-xl p-4 transition-all group"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="font-mono text-sm text-indigo-400 flex-shrink-0">{job.job_id}</span>
                      <span className="text-sm text-gray-300 truncate">{job.source}</span>
                    </div>
                    <div className="flex items-center gap-2 flex-shrink-0 ml-3">
                      <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${STATUS_STYLE[job.status] || STATUS_STYLE.queued}`}>
                        {job.status}
                      </span>
                      <span className="text-xs text-gray-600">{timeAgo(job.created_at)}</span>
                      <span className="text-gray-600 group-hover:text-white transition-colors">→</span>
                    </div>
                  </div>

                  {job.status === "running" && (
                    <div className="mt-2">
                      <div className="flex justify-between text-xs text-gray-600 mb-1">
                        <span>{job.current_stage}</span>
                        <span>{job.progress || 0}%</span>
                      </div>
                      <div className="h-1 bg-surface rounded overflow-hidden">
                        <div className="h-full bg-indigo-500 rounded transition-all" style={{ width: `${job.progress || 0}%` }} />
                      </div>
                    </div>
                  )}

                  {job.status === "done" && job.audio_meta && (
                    <p className="text-xs text-gray-600 mt-1">
                      {job.audio_meta.duration_seconds}s · lang: {job.language} · {job.num_segments} segments
                    </p>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>

      </div>
    </div>
  )
}
