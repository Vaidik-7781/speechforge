let onSignedOut = () => {}
export const whenSignedOut = (fn) => { onSignedOut = fn }

async function parse(res, path) {
  if (res.status === 204) return null
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 401 && !path.includes('/auth/login')) onSignedOut()
    const err = new Error(typeof data?.detail === 'string' ? data.detail : `The server answered with an error (${res.status}).`)
    err.status = res.status
    throw err
  }
  return data
}

export async function api(path, { method = 'GET', json, form, signal } = {}) {
  let res
  try {
    res = await fetch(`/api${path}`, {
      method, signal, credentials: 'same-origin',
      headers: json ? { 'Content-Type': 'application/json' } : undefined,
      body: json ? JSON.stringify(json) : form,
    })
  } catch (e) {
    if (e.name === 'AbortError') throw e
    throw new Error('The server cannot be reached. Check that SpeechForge is running.')
  }
  return parse(res, path)
}

export const get = (p, o) => api(p, o)
export const post = (p, json = {}) => api(p, { method: 'POST', json })
export const patch = (p, json) => api(p, { method: 'PATCH', json })
export const del = (p) => api(p, { method: 'DELETE' })

/** Upload with progress. fetch cannot report how much has been sent. */
export function upload(path, form, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest()
    x.open('POST', `/api${path}`)
    x.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total)
    x.onload = () => {
      let data = null
      try { data = JSON.parse(x.responseText) } catch { /* not JSON */ }
      if (x.status === 401) onSignedOut()
      if (x.status >= 200 && x.status < 300) resolve(data)
      else reject(new Error(typeof data?.detail === 'string' ? data.detail : 'The upload failed.'))
    }
    x.onerror = () => reject(new Error('The upload was interrupted. Check the connection and try again.'))
    x.send(form)
  })
}
