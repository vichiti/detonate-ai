import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useCheckStore } from '../src/stores/check.js'
import { EVENTS } from './quickship-events.js'

// A stand-in for the browser's EventSource that lets the test send events.
class FakeEventSource {
  static last = null
  constructor(url) {
    this.url = url
    this.listeners = {}
    this.closed = false
    FakeEventSource.last = this
  }
  addEventListener(name, listener) {
    this.listeners[name] = listener
  }
  send(name, data) {
    this.listeners[name]({ data: data === undefined ? undefined : JSON.stringify(data) })
  }
  close() {
    this.closed = true
  }
}

// fetch: /demo/* is served from public/demo (the real recordings); /api answers come from apiAnswers.
export let apiAnswers = []
export function demoFile(url) {
  const body = readFileSync(resolve(`public${url}`))
  return new Response(body, { status: 200 })
}
async function route(url) {
  if (url.startsWith('/demo/')) return demoFile(url)
  const next = apiAnswers.shift()
  if (next instanceof Error) throw next
  return next ?? new Response(JSON.stringify({ id: 'job1', events: '/check/job1/events' }), { status: 202 })
}
const apiCalls = () => fetch.mock.calls.filter(([url]) => url.startsWith('/api'))

beforeEach(() => {
  setActivePinia(createPinia())
  apiAnswers = []
  localStorage.clear()
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.stubGlobal('fetch', vi.fn(route))
})

describe('check store', () => {
  it('follows the QuickShip SMS from drop to result', async () => {
    const store = useCheckStore()
    await store.check({ text: 'QuickShip Courier: ... Pay now' })
    expect(store.screen).toBe('live')
    const source = FakeEventSource.last
    expect(source.url).toBe('/api/check/job1/events')

    const [, firstStep] = EVENTS[0]
    source.send('step', firstStep)
    expect(store.helpers.link.status).toBe('waiting')

    for (const [name, data] of EVENTS.slice(1, 4)) source.send(name, data)
    expect(store.found).toEqual({ kind: 'sms_text', links: ['http://quickshlp-courier.test:8090/s/qs4821'] })
    expect(store.helpers.link.status).toBe('working')
    expect(store.helpers.bill.status).toBe('skipped')
    expect(store.helpers.contract.status).toBe('skipped')
    expect(store.hops).toHaveLength(1)

    for (const [name, data] of EVENTS.slice(4, -1)) source.send(name, data)
    expect(store.hops.map((h) => h.arrived_by)).toEqual(['initial', 'http', 'js'])
    expect(store.helpers.link).toMatchObject({ status: 'done', level: 'danger' })
    expect(store.helpers.guardian).toMatchObject({ status: 'done', level: 'danger' })

    source.send(...EVENTS.at(-1))
    expect(store.screen).toBe('result')
    expect(store.verdict.level).toBe('danger')
    expect(source.closed).toBe(true)
  })

  it('sends text and files as form data to /api/check', async () => {
    const store = useCheckStore()
    await store.check({ text: 'hello' })
    let [url, options] = apiCalls()[0]
    expect(url).toBe('/api/check')
    expect(options.body.get('text')).toBe('hello')

    const file = new File(['%PDF'], 'bill.pdf', { type: 'application/pdf' })
    await store.check({ file })
    ;[, options] = apiCalls()[1]
    expect(options.body.get('file').name).toBe('bill.pdf')
    expect(options.body.get('text')).toBeNull()
  })

  it('a link-free message needs no link checker', async () => {
    const store = useCheckStore()
    await store.check({ text: 'KYC expired, reply now' })
    FakeEventSource.last.send('step', { helper: 'classifier', status: 'done', kind: 'sms_text', links: [] })
    expect(store.helpers.link.status).toBe('skipped')
  })

  it('a contract only needs the agreement checker', async () => {
    const store = useCheckStore()
    await store.check({ file: new File(['%PDF'], 'a.pdf', { type: 'application/pdf' }) })
    FakeEventSource.last.send('step', { helper: 'classifier', status: 'done', kind: 'contract', links: [] })
    expect(store.helpers.contract.status).toBe('waiting')
    expect(store.helpers.link.status).toBe('skipped')
    expect(store.helpers.bill.status).toBe('skipped')
  })

  it('several links: done only when the last one finishes, at the worst level', async () => {
    const store = useCheckStore()
    await store.check({ text: 'two links' })
    const source = FakeEventSource.last
    source.send('step', { helper: 'link', status: 'working' })
    source.send('step', { helper: 'link', status: 'working' })
    source.send('step', { helper: 'link', status: 'done', level: 'danger' })
    expect(store.helpers.link.status).toBe('working')
    source.send('step', { helper: 'link', status: 'done', level: 'caution' })
    expect(store.helpers.link).toMatchObject({ status: 'done', level: 'danger' })
  })

  it('a lost connection or server error shows a friendly error', async () => {
    const store = useCheckStore()
    await store.check({ text: 'x' })
    FakeEventSource.last.send('error') // EventSource's own error: no data
    await vi.waitFor(() => expect(store.error).toBe('live.failed'))
    expect(FakeEventSource.last.closed).toBe(true)

    await store.check({ text: 'y' })
    FakeEventSource.last.send('error', { error: 'the check failed' })
    await vi.waitFor(() => expect(store.error).toBe('live.failed'))
    expect(store.demo).toBe(false) // not a demo sample: no recording is shown
  })

  it.each([
    [503, 'errors.busy'],
    [500, 'errors.generic'],
  ])('HTTP %i becomes %s', async (status, key) => {
    apiAnswers = [new Response('{}', { status })]
    const store = useCheckStore()
    await store.check({ text: 'x' })
    expect(store.error).toBe(key)
  })

  it('server unreachable', async () => {
    apiAnswers = [new TypeError('Failed to fetch')]
    const store = useCheckStore()
    await store.check({ text: 'x' })
    expect(store.error).toBe('errors.network')
  })

  it('reset goes back to the drop zone', async () => {
    const store = useCheckStore()
    await store.check({ text: 'x' })
    store.reset()
    expect(store.screen).toBe('drop')
    expect(store.hops).toEqual([])
  })
})
