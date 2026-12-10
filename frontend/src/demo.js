// Offline demo mode: if the checker can't be reached during a demo, replay a recorded check
// of the same demo sample (frontend/public/demo, made by scripts/demo.py record).
// It only ever replays for our 5 demo samples, and the screen always says it's a recording.

const BASE = `${import.meta.env.BASE_URL || '/'}demo/`
export const timing = { gap: 250, maxTotal: 4000 } // ms between replayed events, and at most in all

let loading = null

/** Fetch the manifest and every recording once, early, so a later network drop doesn't matter. */
export function preloadDemo() {
  loading ??= (async () => {
    const manifest = await (await fetch(`${BASE}manifest.json`)).json()
    const recordings = await Promise.all(manifest.map(async (entry) => [entry.name, await (await fetch(`${BASE}${entry.name}.json`)).json()]))
    return { manifest, recordings: Object.fromEntries(recordings) }
  })().catch(() => {
    loading = null // try again next time
    return null
  })
  return loading
}

export function demoForced() {
  return new URLSearchParams(globalThis.location?.search || '').has('demo')
}

async function rawBytes(input) {
  if (input.file) return new Uint8Array(await input.file.arrayBuffer())
  return new TextEncoder().encode(input.text.replace(/\r\n/g, '\n').trim())
}

/** sha256 (hex) of what would be sent, or null where the browser has no crypto.subtle (plain http on a LAN). */
async function sha256(bytes) {
  const subtle = globalThis.crypto?.subtle
  if (!subtle) return null
  const digest = new Uint8Array(await subtle.digest('SHA-256', bytes))
  return [...digest].map((b) => b.toString(16).padStart(2, '0')).join('')
}

/** The recorded events for this input if it's one of the demo samples, else null. */
export async function findRecording(input) {
  const demo = await preloadDemo()
  if (!demo || (!input.text && !input.file)) return null
  const bytes = await rawBytes(input)
  const hash = await sha256(bytes)
  const entry = demo.manifest.find((e) => (hash ? e.sha256 === hash : e.size === bytes.length))
  return entry ? demo.recordings[entry.name] : null
}

/** Play recorded events to onEvent with short gaps. Returns a function that stops it. */
export function replay(events, onEvent) {
  const gap = Math.min(timing.gap, timing.maxTotal / Math.max(events.length, 1))
  const timers = events.map(([name, data], i) => setTimeout(() => onEvent(name, data), gap * (i + 1)))
  return () => timers.forEach(clearTimeout)
}
