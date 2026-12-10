import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import DropZone from '../src/components/DropZone.vue'
import LiveScreen from '../src/components/LiveScreen.vue'
import ResultScreen from '../src/components/ResultScreen.vue'
import en from '../src/i18n/en.js'
import hi from '../src/i18n/hi.js'
import { useCheckStore } from '../src/stores/check.js'
import { EVENTS, VERDICT } from './quickship-events.js'
import { mountWith } from './setup.js'

function fileOf(name, type, size) {
  const file = new File(['x'], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

async function choose(wrapper, file) {
  const input = wrapper.find('[data-test=file]')
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
}

describe('drop zone', () => {
  it('"Check it" works only once something is pasted', async () => {
    const wrapper = mountWith(DropZone)
    expect(wrapper.find('[data-test=check]').element.disabled).toBe(true)
    await wrapper.find('[data-test=text]').setValue('QuickShip: pay now http://x.test')
    expect(wrapper.find('[data-test=check]').element.disabled).toBe(false)
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('check')[0]).toEqual([{ text: 'QuickShip: pay now http://x.test' }])
  })

  it('takes a PDF', async () => {
    const wrapper = mountWith(DropZone)
    const pdf = fileOf('bill.pdf', 'application/pdf', 1000)
    await choose(wrapper, pdf)
    expect(wrapper.text()).toContain('bill.pdf')
    await wrapper.find('form').trigger('submit')
    expect(wrapper.emitted('check')[0]).toEqual([{ file: pdf }])
  })

  it.each([
    ['huge.pdf', 'application/pdf', 12 * 1024 * 1024, en.drop.tooBig],
    ['notes.txt', 'text/plain', 10, en.drop.wrongType],
  ])('refuses %s', async (name, type, size, message) => {
    const wrapper = mountWith(DropZone)
    await choose(wrapper, fileOf(name, type, size))
    expect(wrapper.find('[role=alert]').text()).toBe(message)
    expect(wrapper.find('[data-test=check]').element.disabled).toBe(true)
  })

  it('refuses text over 5,000 characters', async () => {
    const wrapper = mountWith(DropZone)
    await wrapper.find('[data-test=text]').setValue('a'.repeat(5001))
    expect(wrapper.find('[role=alert]').text()).toBe(en.drop.tooLong)
  })
})

describe('live screen', () => {
  it('lights the helpers and lists the hops', async () => {
    const wrapper = mountWith(LiveScreen)
    const store = useCheckStore()
    for (const [name, data] of EVENTS.slice(0, 7)) store.handle(name, data)
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-test=found]').text()).toContain('Looks like a message with 1 link')
    expect(wrapper.find('[data-test=helper-link]').attributes('data-status')).toBe('done')
    expect(wrapper.find('[data-test=helper-bill]').text()).toContain('Not needed')
    expect(wrapper.findAll('[data-test=hops] li').map((li) => li.text().split('http')[0].trim())).toEqual([
      '1. Opened the link', '2. Moved by the server', '3. Moved by a hidden script'])
  })
})

describe('result screen', () => {
  function showVerdict(locale, verdict = VERDICT) {
    return mountWith(ResultScreen, { locale, before: () => { useCheckStore().verdict = verdict } })
  }

  it('red light, plain sentence and reasons', async () => {
    const wrapper = showVerdict('en')
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-test=light]').attributes('data-colour')).toBe('red')
    expect(wrapper.find('[data-test=light]').text()).toContain('STOP')
    expect(wrapper.find('[data-test=headline]').text()).toBe(VERDICT.headline_en)
    const reasons = wrapper.findAll('[data-test=reasons] li').map((li) => li.find('p').text())
    expect(reasons).toEqual(['Asks for card details and OTP together', 'Imitates a well-known company', 'Rushes you to act'])
    expect(wrapper.text()).toContain('Courier name spelled wrong in the link') // the AI's own note, labelled
    expect(wrapper.find('img').attributes('src')).toBe('data:image/jpeg;base64,AAAA')
  })

  it('in Hindi', async () => {
    const wrapper = showVerdict('hi')
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-test=light]').text()).toContain('रुकिए')
    expect(wrapper.find('[data-test=headline]').text()).toBe(VERDICT.headline_hi)
    expect(wrapper.text()).toContain('कार्ड की जानकारी और OTP एक साथ माँगता है')
  })

  it('shows contract clauses in the chosen language', async () => {
    const clause = { type: 'clause', clause_id: 'c_009', number: '4', title: 'Security Deposit', name: 'x',
      category: 'deposit_forfeiture', severity: 'high', boxes: [], item: 'contract',
      explanation: { en: 'You lose the full deposit.', hi: 'पूरी डिपॉज़िट चली जाएगी।' } }
    const wrapper = showVerdict('hi', { ...VERDICT, evidence: [clause] })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-test=clauses]').text()).toContain('शर्त 4: Security Deposit')
    expect(wrapper.find('[data-test=clauses]').text()).toContain('पूरी डिपॉज़िट चली जाएगी।')
  })

  it.each([['safe', 'green', 'LOOKS OK'], ['caution', 'amber', 'CAREFUL']])('%s is %s', async (level, colour, word) => {
    const wrapper = showVerdict('en', { ...VERDICT, level, colour, reasons: [], evidence: [] })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-test=light]').attributes('data-colour')).toBe(colour)
    expect(wrapper.find('[data-test=light]').text()).toContain(word)
  })
})

describe('translations', () => {
  it('every rule code in rules.py has a title in English and Hindi', () => {
    const rules = readFileSync(resolve(__dirname, '../../server/app/guardian/rules.py'), 'utf8')
    const codes = [...new Set(rules.match(/"(?:link|bill|doc|domain|contract|text)\.[a-z_]+"/g).map((c) => c.slice(1, -1)))]
    expect(codes.length).toBeGreaterThan(30)
    for (const code of codes) {
      expect(en.reasons[code], code).toBeTruthy()
      expect(hi.reasons[code], code).toMatch(/[ऀ-ॿ]/)
    }
  })

  it('Hindi has every English key', () => {
    const keys = (obj, prefix = '') => Object.entries(obj).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}`])
    expect(keys(hi).sort()).toEqual(keys(en).sort())
  })
})
