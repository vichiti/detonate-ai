// "Try a demo sample" buttons: one tap loads a demo sample into the drop zone.
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DropZone from '../src/components/DropZone.vue'
import en from '../src/i18n/en.js'
import hi from '../src/i18n/hi.js'
import { SAMPLES } from '../src/samples.js'
import { mountWith } from './setup.js'

const sha = (bytes) => createHash('sha256').update(bytes).digest('hex')
const publicSample = (file) => readFileSync(resolve('public/samples', file))
const MANIFEST = JSON.parse(readFileSync(resolve('public/demo/manifest.json'), 'utf8'))
const ORIGINALS = {
  'sms.txt': '../demo-samples/phishing_site/sms.txt',
  'invoice_clean.pdf': '../demo-samples/files/invoice_clean.pdf',
  'invoice_qr_mismatch.pdf': '../demo-samples/files/invoice_qr_mismatch.pdf',
  'invoice_hidden_prompt.pdf': '../demo-samples/files/invoice_hidden_prompt.pdf',
  'rental_agreement_unfair.pdf': '../demo-samples/files/rental_agreement_unfair.pdf',
}

describe('the sample files', () => {
  it.each(SAMPLES.map((s) => [s.file]))('%s is an exact copy of demo-samples/', (file) => {
    expect(sha(publicSample(file))).toBe(sha(readFileSync(resolve(ORIGINALS[file]))))
  })

  it.each(SAMPLES.map((s) => [s.file]))('%s matches a recorded demo check', (file) => {
    const bytes = file.endsWith('.txt') ? Buffer.from(publicSample(file).toString('utf8').trim()) : publicSample(file)
    expect(MANIFEST.map((m) => m.sha256)).toContain(sha(bytes))
  })

  it('every button has a label in English and Hindi', () => {
    for (const { id } of SAMPLES) {
      expect(en.drop.sample[id]).toBeTruthy()
      expect(hi.drop.sample[id]).toBeTruthy()
    }
  })
})

describe('sample buttons', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async (url) => new Response(publicSample(url.replace('/samples/', '')))))
  })
  afterEach(() => vi.unstubAllGlobals())

  it('the scam text button fills in the message', async () => {
    const wrapper = mountWith(DropZone)
    await wrapper.find('[data-test=sample-sms]').trigger('click')
    await flushPromises()
    expect(fetch).toHaveBeenCalledWith('/samples/sms.txt')
    await wrapper.find('form').trigger('submit')
    const sent = wrapper.emitted('check')[0][0]
    expect(sent.text).toMatch(/^QuickShip Courier: your parcel QS4821/)
    expect(sha(Buffer.from(sent.text))).toBe(MANIFEST.find((m) => m.name === 'sms_quickship').sha256)
  })

  it('a bill button chooses the PDF', async () => {
    const wrapper = mountWith(DropZone)
    await wrapper.find('[data-test=sample-qr]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('invoice_qr_mismatch.pdf')
    await wrapper.find('form').trigger('submit')
    const { file } = wrapper.emitted('check')[0][0]
    expect(file.type).toBe('application/pdf')
    expect(file.size).toBe(publicSample('invoice_qr_mismatch.pdf').length)
  })

  it('says so if a sample cannot be loaded', async () => {
    fetch.mockResolvedValueOnce(new Response('', { status: 404 }))
    const wrapper = mountWith(DropZone)
    await wrapper.find('[data-test=sample-rental]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=alert]').text()).toBe(en.drop.sampleFailed)
    expect(wrapper.find('[data-test=check]').element.disabled).toBe(true)
  })
})
