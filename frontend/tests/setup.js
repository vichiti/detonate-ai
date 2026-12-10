import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { makeI18n } from '../src/i18n/index.js'

export function mountWith(component, { locale = 'en', props = {}, before = () => {} } = {}) {
  const pinia = createPinia()
  setActivePinia(pinia)
  before() // e.g. put a verdict in the store before the screen appears
  return mount(component, { props, global: { plugins: [pinia, makeI18n(locale)] } })
}
