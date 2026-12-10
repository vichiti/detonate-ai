import { createI18n } from 'vue-i18n'
import en from './en.js'
import hi from './hi.js'

const saved = typeof localStorage !== 'undefined' ? localStorage.getItem('language') : null

// Reason titles are written flat, keyed by rule code ("link.card_and_otp_together").
// vue-i18n reads dots as a path, so nest them: reasons.link.card_and_otp_together.
function nestReasons(messages) {
  const reasons = {}
  for (const [code, title] of Object.entries(messages.reasons)) {
    const [group, name] = code.split('.')
    reasons[group] = { ...reasons[group], [name]: title }
  }
  return { ...messages, reasons }
}

export function makeI18n(locale = saved || 'en') {
  return createI18n({
    legacy: false,
    locale,
    fallbackLocale: 'en',
    messages: { en: nestReasons(en), hi: nestReasons(hi) },
  })
}

export function setLanguage(i18n, locale) {
  i18n.global.locale.value = locale
  localStorage.setItem('language', locale)
  document.documentElement.lang = locale
}
