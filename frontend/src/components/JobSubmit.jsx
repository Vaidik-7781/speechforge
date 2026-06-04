import { useState } from "react"
import { submitJob } from "../hooks/useJob"

const INDIAN_LANGS = [
  { code: "auto", label: "Auto-detect language" },
  { code: "hi",   label: "Hindi (हिन्दी)" },
  { code: "ta",   label: "Tamil (தமிழ்)" },
  { code: "te",   label: "Telugu (తెలుగు)" },
  { code: "bn",   label: "Bengali (বাংলা)" },
  { code: "kn",   label: "Kannada (ಕನ್ನಡ)" },
  { code: "ml",   label: "Malayalam (മലയാളം)" },
  { code: "mr",   label: "Marathi (मराठी)" },
  { code: "gu",   label: "Gujarati (ગુજરાતી)" },
  { code: "pa",   label: "Punjabi (ਪੰਜਾਬੀ)" },
  { code: "en",   label: "English" },
]

export default function JobSubmit({ onJobCreated }) {
  const [source, setSource]       = useState("")
  const [language, setLanguage]   = useState("auto")
  const [speakers, setSpeakers]   = useState("")
  const [loading, setLoading]     = useState(false)
  const [err, setErr]             = useState("")

  const handleSubmit = async () => {
    if (!source.trim()) { setErr("Please enter a YouTube URL or file path."); return }
    setErr(""); setLoading(true)
    try {
      const job = await submitJob(source.trim(), language, speakers ? parseInt(speakers) : null)
      onJobCreated(job.job_id)
    } catch (e) {
      setErr(e.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <h2 className="text-sm font-medium text-white mb-4">Submit new annotation job</h2>

      <div className="space-y-3">
        <div>
          <label className="text-xs text-gray-400 mb-1 block">YouTube URL or local file path</label>
          <input
            type="text"
            value={source}
            onChange={e => setSource(e.target.value)}
            onKeyDown={e => e.key === "Enter" && handleSubmit()}
            placeholder="https://youtube.com/watch?v=... or /data/audio.wav"
            className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-sm text-white placeholder-gray-600 focus:outline-none focus:border-indigo-500"
          />
        </div>

        <div className="flex gap-3">
          <div className="flex-1">
            <label className="text-xs text-gray-400 mb-1 block">Language</label>
            <select
              value={language}
              onChange={e => setLanguage(e.target.value)}
              className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500"
            >
              {INDIAN_LANGS.map(l => (
                <option key={l.code} value={l.code}>{l.label}</option>
              ))}
            </select>
          </div>
          <div className="w-36">
            <label className="text-xs text-gray-400 mb-1 block">Speaker count (optional)</label>
            <input
              type="number"
              value={speakers}
              onChange={e => setSpeakers(e.target.value)}
              placeholder="auto"
              min="1" max="10"
              className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-sm text-white placeholder-gray-600 focus:outline-none focus:border-indigo-500"
            />
          </div>
        </div>

        {err && <p className="text-xs text-red-400">{err}</p>}

        <button
          onClick={handleSubmit}
          disabled={loading}
          className="w-full bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-medium py-2.5 rounded-lg transition-colors"
        >
          {loading ? "Submitting…" : "Run pipeline →"}
        </button>
      </div>

      <div className="mt-4 pt-4 border-t border-border">
        <p className="text-xs text-gray-500 mb-2">Pipeline stages</p>
        <div className="flex flex-wrap gap-2">
          {["yt-dlp + FFmpeg","librosa · soundfile · torchaudio","Whisper ASR","pyannote diarization","wav2vec2 emotion","JSON · RTTM · CSV"].map((s,i) => (
            <span key={i} className="text-xs bg-surface border border-border text-gray-400 px-2 py-0.5 rounded-full">{s}</span>
          ))}
        </div>
      </div>
    </div>
  )
}
