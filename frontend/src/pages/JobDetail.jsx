import { useJob } from "../hooks/useJob"
import PipelineStatus from "../components/PipelineStatus"
import DiarizationView from "../components/DiarizationView"
import EmotionChart from "../components/EmotionChart"
import ExportPanel from "../components/ExportPanel"
import TranscriptView from "../components/TranscriptView"

export default function JobDetail({ jobId, onBack }) {
  const { job, error } = useJob(jobId)

  const isDone = job?.status === "done"
  const segments    = job?.segments || []
  const diarSegs    = job?.diarization_segments || []
  const duration    = job?.audio_meta?.duration_seconds || 0
  const emotionDist = job?.emotion_distribution || {}

  return (
    <div className="min-h-screen bg-surface text-white">
      <div className="max-w-5xl mx-auto px-4 py-8">

        {/* Header */}
        <div className="flex items-center gap-4 mb-8">
          <button
            onClick={onBack}
            className="text-sm text-gray-500 hover:text-white transition-colors"
          >
            ← Back
          </button>
          <div className="flex-1 min-w-0">
            <h1 className="text-lg font-semibold">Job <span className="font-mono text-indigo-400">{jobId}</span></h1>
            {job && (
              <p className="text-xs text-gray-500 mt-0.5 truncate">{job.source}</p>
            )}
          </div>
          {job?.detected_language && (
            <div className="flex-shrink-0 text-right">
              <p className="text-xs text-gray-500">Language detected</p>
              <p className="text-sm font-medium text-white">{job.language_name || job.detected_language}</p>
            </div>
          )}
        </div>

        {error && (
          <div className="mb-6 p-4 bg-red-900/20 border border-red-800 rounded-xl text-sm text-red-400">
            Failed to load job: {error}
          </div>
        )}

        {!job && !error && (
          <div className="flex items-center justify-center py-20">
            <div className="text-center">
              <div className="w-8 h-8 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin mx-auto mb-3" />
              <p className="text-sm text-gray-500">Loading job…</p>
            </div>
          </div>
        )}

        {job && (
          <div className="space-y-5">

            {/* Audio metadata bar */}
            {job.audio_meta && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {[
                  { label: "Duration",     value: `${job.audio_meta.duration_seconds}s` },
                  { label: "Sample rate",  value: `${job.audio_meta.processed_sr / 1000}kHz mono` },
                  { label: "Original",     value: `${job.audio_meta.original_sr / 1000}kHz · ${job.audio_meta.original_channels}ch` },
                  { label: "RMS level",    value: `${job.audio_meta.rms_db} dB` },
                ].map(m => (
                  <div key={m.label} className="bg-card border border-border rounded-lg px-3 py-2.5">
                    <p className="text-xs text-gray-500">{m.label}</p>
                    <p className="text-sm font-medium text-white mt-0.5">{m.value}</p>
                  </div>
                ))}
              </div>
            )}

            {/* Pipeline status */}
            <PipelineStatus job={job} />

            {/* Diarization + Emotion side by side */}
            {isDone && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <DiarizationView segments={diarSegs} duration={duration} />
                <EmotionChart distribution={emotionDist} />
              </div>
            )}

            {/* Transcript */}
            {isDone && segments.length > 0 && (
              <TranscriptView segments={segments} />
            )}

            {/* Export */}
            <ExportPanel jobId={jobId} isDone={isDone} />

          </div>
        )}
      </div>
    </div>
  )
}
