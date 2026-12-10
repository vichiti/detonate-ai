// Talks to the API server through /api (the Vite dev server forwards it).

export const MAX_TEXT = 5000
export const MAX_BYTES = 10 * 1024 * 1024
export const FILE_TYPES = ['image/png', 'image/jpeg', 'application/pdf']

export class CheckError extends Error {
  constructor(key) {
    super(key)
    this.key = key // an i18n key, e.g. "errors.busy"
  }
}

/** Start a check. Returns { id, events, result }. */
export async function startCheck({ text, file }) {
  const form = new FormData()
  if (file) form.append('file', file)
  else form.append('text', text)

  let response
  try {
    response = await fetch('/api/check', { method: 'POST', body: form })
  } catch {
    throw new CheckError('errors.network')
  }
  if (response.status === 503) throw new CheckError('errors.busy')
  if (!response.ok) throw new CheckError('errors.generic')
  return response.json()
}

/**
 * Follow a check's live events. onEvent(name, data) gets step, hop, verdict and error;
 * 'lost' means the connection broke. Returns a function that stops following.
 */
export function followCheck(eventsUrl, onEvent) {
  const source = new EventSource('/api' + eventsUrl)
  for (const name of ['step', 'hop', 'verdict']) {
    source.addEventListener(name, (event) => onEvent(name, JSON.parse(event.data)))
  }
  // "error" is both our server's event (with data) and EventSource's own connection error (without).
  source.addEventListener('error', (event) => {
    onEvent(event.data ? 'error' : 'lost', event.data ? JSON.parse(event.data) : null)
  })
  return () => source.close()
}
