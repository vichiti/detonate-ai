// Feature 14: offline demo mode, the access code, and the rate-limit message.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LiveScreen from '../src/components/LiveScreen.vue'
import { findRecording, timing } from '../src/demo.js'
import en from '../src/i18n/en.js'
import hi from '../src/i18n/hi.js'
import { useCheckStore } from '../src/stores/check.js'
import { mountWith } from './setup.js'

const DEMO = resolve('../demo-samples')
const SMS = readFileSync(resolve(DEMO, 'phishing_site/sms.txt'), 'utf8')
const pdf = (name) => new File([readFileSync(resolve(DEMO, 'files', name))], name, { type: 'application/pdf' })

let apiAnswers = []
function route(url) {
  if (url.startsWith('/demo/')) return new Response(readFileSync(resolve(`public${url}`)))
  const next = apiAnswers.shift()
  if (next instanceof Error) throw next
  return next ?? new Response(JSON.stringify({ id: 'job1', events: '/check/job1/events' }), { status: 202 })
}
const apiCalls = () => fetch.mock.calls.filter(([url]) => url.startsWith('/api'))
const offline = () => [new TypeError('Failed to fetch')]

class NoEventSource {
  addEventListener() {}
  close() {}
}

beforeEach(() => {
  setActivePinia(createPinia())
  apiAnswers = []
  localStorage.clear()
  timing.gap = 1
  vi.stubGlobal('fetch', vi.fn(route))
  vi.stubGlobal('EventSource', NoEventSource)
})

afterEach(() => vi.unstubAllGlobals())

describe('finding the recording', () => {
  it('matches the demo samples by sha256', async () => {
    expect((await findRecording({ text: SMS })).at(-1)[1].level).toBe('danger')
    expect((await findRecording({ text: `  ${SMS.replace(/\n/g, '\r\n')}\n` })).at(-1)[0]).toBe('verdict')
    expect((await findRecording({ file: pdf('invoice_clean.pdf') })).at(-1)[1].level).toBe('safe')
    expect((await findRecording({ file: pdf('invoice_qr_mismatch.pdf') })).at(-1)[1].level).toBe('block')
  })

  it('never matches anything else', async () => {
    expect(await findRecording({ text: `${SMS} Reply STOP` })).toBeNull()
    expect(await findRecording({ file: new File(['%PDF-1.7 mine'], 'mine.pdf', { type: 'application/pdf' }) })).toBeNull()
  })

  it('matches by size where the browser has no crypto.subtle (plain http on a LAN)', async () => {
    vi.stubGlobal('crypto', {})
    expect((await findRecording({ file: pdf('rental_agreement_unfair.pdf') })).at(-1)[1].level).toBe('danger')
  })
})

describe('offline demo mode', () => {
  it('a demo sample replays its recording when the checker is unreachable', async () => {
    apiAnswers = offline()
    const store = useCheckStore()
    await store.check({ text: SMS })
    expect(store.demo).toBe(true)
    expect(store.error).toBeNull()
    await vi.waitFor(() => expect(store.screen).toBe('result'))
    expect(store.verdict.level).toBe('danger')
    expect(store.hops.map((h) => h.arrived_by)).toEqual(['initial', 'http', 'js'])
    expect(store.helpers.link).toMatchObject({ status: 'done', level: 'danger' })
  })

  it('also when the server is busy, rate-limited or fails mid-check', async () => {
    for (const status of [429, 502, 503]) {
      apiAnswers = [new Response('{}', { status })]
      const store = useCheckStore()
      await store.check({ file: pdf('invoice_hidden_prompt.pdf') })
      await vi.waitFor(() => expect(store.verdict?.level).toBe('block'))
      expect(store.demo).toBe(true)
    }
  })

  it('anything else still shows the error', async () => {
    apiAnswers = offline()
    const store = useCheckStore()
    await store.check({ text: 'Your KYC expired, reply now' })
    expect(store.error).toBe('errors.network')
    expect(store.demo).toBe(false)
  })

  it('?demo=1 replays without asking the server', async () => {
    vi.stubGlobal('location', { search: '?demo=1' })
    const store = useCheckStore()
    await store.check({ file: pdf('invoice_clean.pdf') })
    await vi.waitFor(() => expect(store.verdict?.level).toBe('safe'))
    expect(apiCalls()).toHaveLength(0)
  })

  it('the live screen says it is a recording, in both languages', async () => {
    const wrapper = mountWith(LiveScreen, { before: () => { useCheckStore().demo = true } })
    expect(wrapper.find('[data-test=demo-banner]').text()).toContain(en.demo.banner)
    expect(hi.demo.banner).toContain('रिकॉर्ड')
  })
})

describe('access code and limits', () => {
  it('asks for the access code and retries with it', async () => {
    apiAnswers = [new Response('{}', { status: 401 })]
    const wrapper = mountWith(LiveScreen)
    const store = useCheckStore()
    await store.check({ text: SMS })
    expect(store.error).toBe('errors.accessCode')
    expect(store.demo).toBe(false) // a wrong code is not a network problem: no recording
    await wrapper.vm.$nextTick()

    await wrapper.find('[data-test=access-code]').setValue(' sunrise-2026 ')
    await wrapper.find('form').trigger('submit')
    await vi.waitFor(() => expect(apiCalls()).toHaveLength(2))
    expect(apiCalls()[1][1].headers).toEqual({ 'X-Access-Code': 'sunrise-2026' })
    expect(localStorage.getItem('detonate-access-code')).toBe('sunrise-2026')
  })

  it('rate limited (not a demo sample): asks to wait', async () => {
    apiAnswers = [new Response('{}', { status: 429 })]
    const store = useCheckStore()
    await store.check({ text: 'hello' })
    expect(store.error).toBe('errors.tooMany')
    expect(en.errors.tooMany).toContain('wait a minute')
    expect(hi.errors.tooMany).toBeTruthy()
  })
})
