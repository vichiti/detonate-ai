import { beforeEach, describe, expect, it } from 'vitest'
import RescueChecklist from '../src/components/RescueChecklist.vue'
import ResultScreen from '../src/components/ResultScreen.vue'
import en from '../src/i18n/en.js'
import hi from '../src/i18n/hi.js'
import { RESCUE_STEPS } from '../src/rescue.js'
import { useCheckStore } from '../src/stores/check.js'
import { VERDICT } from './quickship-events.js'
import { mountWith } from './setup.js'

beforeEach(() => localStorage.clear())

const COLOURS = { safe: 'green', caution: 'amber', danger: 'red', block: 'red' }

function resultFor(level) {
  return mountWith(ResultScreen, {
    before() {
      useCheckStore().verdict = { ...VERDICT, level, colour: COLOURS[level] }
      useCheckStore().screen = 'result'
    },
  })
}

const checklist = (options = {}) => mountWith(RescueChecklist, { props: { checkId: 'job-1' }, ...options })

async function sayYes(wrapper) {
  await wrapper.find('[data-test=rescue-yes]').trigger('click')
}

describe('rescue checklist', () => {
  it.each(['danger', 'block'])('asks the question after a %s verdict', (level) => {
    const wrapper = resultFor(level)
    expect(wrapper.find('[data-test=rescue]').text()).toContain(en.rescue.question)
  })

  it.each(['safe', 'caution'])('does not ask after a %s verdict', (level) => {
    expect(resultFor(level).find('[data-test=rescue]').exists()).toBe(false)
  })

  it('"No" shows what to do instead, and no steps', async () => {
    const wrapper = checklist()
    await wrapper.find('[data-test=rescue-no]').trigger('click')
    expect(wrapper.find('[data-test=rescue-safe]').text()).toContain(en.rescue.safe)
    expect(wrapper.findAll('[data-test^=step-]')).toHaveLength(0)
  })

  it('"Yes" shows all 7 steps, and every one can be ticked and unticked', async () => {
    const wrapper = checklist()
    await sayYes(wrapper)
    expect(wrapper.findAll('[data-test^=step-]')).toHaveLength(7)
    const progress = () => wrapper.find('[data-test=rescue-progress]').text()
    expect(progress()).toBe('0 of 7 done')

    for (const [i, step] of RESCUE_STEPS.entries()) {
      const tick = wrapper.find(`[data-test=tick-${step.id}]`)
      expect(tick.element.checked).toBe(false)
      await tick.setValue(true)
      expect(tick.element.checked).toBe(true)
      expect(progress()).toBe(`${i + 1} of 7 done`)
      expect(wrapper.find('[data-test=rescue-done]').exists()).toBe(i === 6)
    }
    expect(wrapper.find('[data-test=rescue-done]').text()).toContain(en.rescue.allDone)

    await wrapper.find('[data-test=tick-save_proof]').setValue(false)
    expect(progress()).toBe('6 of 7 done')
    expect(wrapper.find('[data-test=rescue-done]').exists()).toBe(false)
  })

  it('shows 1930 as text and as a call link, and the official sites as text and links', async () => {
    const wrapper = checklist()
    await sayYes(wrapper)
    const call = wrapper.find('[data-test=step-call_1930] [data-test=call]')
    expect(call.attributes('href')).toBe('tel:1930')
    expect(call.text()).toContain('1930')

    for (const [id, site] of [['report_online', 'cybercrime.gov.in'], ['report_number', 'sancharsaathi.gov.in']]) {
      const link = wrapper.find(`[data-test=step-${id}] [data-test=site]`)
      expect(link.text()).toContain(site)
      expect(link.attributes('href')).toBe(`https://${site}`)
      expect(link.attributes('target')).toBe('_blank')
      expect(link.attributes('rel')).toContain('noopener')
    }
  })

  it('speaks Hindi, keeping the number and addresses as they are', async () => {
    const wrapper = checklist({ locale: 'hi' })
    expect(wrapper.text()).toContain(hi.rescue.question)
    expect(wrapper.find('[data-test=rescue-yes]').text()).toBe('हाँ')
    await sayYes(wrapper)
    for (const step of RESCUE_STEPS) {
      expect(wrapper.find(`[data-test=step-${step.id}]`).text()).toContain(hi.rescue.steps[step.id].title)
    }
    expect(wrapper.find('[data-test=call]').text()).toContain('1930')
    expect(wrapper.text()).toContain('cybercrime.gov.in')
    expect(wrapper.find('[data-test=rescue-progress]').text()).toBe('7 में से 0 हो गए')
  })

  it('remembers ticks for the same check, but not for another', async () => {
    const first = checklist()
    await sayYes(first)
    await first.find('[data-test=tick-call_1930]').setValue(true)
    first.unmount()

    const again = checklist()
    expect(again.find('[data-test=tick-call_1930]').element.checked).toBe(true)
    expect(again.find('[data-test=rescue-progress]').text()).toBe('1 of 7 done')

    const other = mountWith(RescueChecklist, { props: { checkId: 'job-2' } })
    expect(other.find('[data-test=rescue-yes]').exists()).toBe(true)
  })
})
