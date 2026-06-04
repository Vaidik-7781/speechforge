import { useState, useEffect, useRef } from "react"

const API = "http://localhost:8000"

export function useJob(jobId) {
  const [job, setJob] = useState(null)
  const [error, setError] = useState(null)
  const intervalRef = useRef(null)

  useEffect(() => {
    if (!jobId) return
    const poll = async () => {
      try {
        const res = await fetch(`${API}/jobs/${jobId}`)
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        const data = await res.json()
        setJob(data)
        if (data.status === "done" || data.status === "failed") {
          clearInterval(intervalRef.current)
        }
      } catch (e) {
        setError(e.message)
      }
    }
    poll()
    intervalRef.current = setInterval(poll, 2000)
    return () => clearInterval(intervalRef.current)
  }, [jobId])

  return { job, error }
}

export function useJobList() {
  const [jobs, setJobs] = useState([])
  const [loading, setLoading] = useState(true)

  const refresh = async () => {
    try {
      const res = await fetch(`${API}/jobs`)
      const data = await res.json()
      setJobs(data)
    } catch (_) {}
    finally { setLoading(false) }
  }

  useEffect(() => {
    refresh()
    const id = setInterval(refresh, 3000)
    return () => clearInterval(id)
  }, [])

  return { jobs, loading, refresh }
}

export async function submitJob(source, language = "auto", numSpeakers = null) {
  const res = await fetch(`${API}/jobs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source, language, num_speakers: numSpeakers }),
  })
  if (!res.ok) {
    const err = await res.json()
    throw new Error(err.detail || "Submission failed")
  }
  return res.json()
}
