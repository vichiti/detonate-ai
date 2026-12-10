import { defineStore } from 'pinia'
import { CheckError, followCheck, startCheck } from '../api.js'

const LEVELS = ['safe', 'caution', 'danger', 'block']
const HELPERS = ['link', 'bill', 'contract', 'guardian']
// Which helpers each kind of input needs (the classifier decides the kind).
const NEEDED = { sms_text: ['link'], url: ['link'], bill: ['bill'], contract: ['contract'] }

function freshHelpers() {
  return Object.fromEntries(HELPERS.map((name) => [name, { status: 'waiting', level: null, running: 0 }]))
}

function worse(a, b) {
  return LEVELS.indexOf(a) >= LEVELS.indexOf(b) ? a : b
}

export const useCheckStore = defineStore('check', {
  state: () => ({
    screen: 'drop', // drop -> live -> result
    helpers: freshHelpers(),
    found: null, // { kind, links } once the classifier is done
    hops: [],
    verdict: null,
    error: null, // an i18n key
    file: null, // the uploaded file, kept in the browser for the document viewer
    stop: null,
  }),

  actions: {
    async check(input) {
      this.reset()
      this.file = input.file || null
      this.screen = 'live'
      try {
        const job = await startCheck(input)
        this.stop = followCheck(job.events, (name, data) => this.handle(name, data))
      } catch (error) {
        this.error = error instanceof CheckError ? error.key : 'errors.generic'
      }
    },

    handle(name, data) {
      if (name === 'step') this.step(data)
      else if (name === 'hop') this.hops.push(data)
      else if (name === 'verdict') {
        this.verdict = data
        this.screen = 'result'
        this.finish()
      } else if (!this.verdict) {
        // 'error' from the server, or 'lost' connection before the verdict came
        this.error = 'live.failed'
        this.finish()
      }
    },

    step({ helper, status, level, kind, links }) {
      if (helper === 'classifier') {
        if (status !== 'done') return
        this.found = { kind, links: links || [] }
        const needed = kind === 'sms_text' || kind === 'url' ? (links?.length ? ['link'] : []) : NEEDED[kind] || []
        for (const name of ['link', 'bill', 'contract']) {
          if (!needed.includes(name)) this.helpers[name].status = 'skipped'
        }
        return
      }
      const one = this.helpers[helper]
      if (!one) return
      if (status === 'working') {
        one.running += 1 // a message can have several links
        one.status = 'working'
      } else if (status === 'done') {
        one.running = Math.max(0, one.running - 1)
        one.level = one.level ? worse(one.level, level) : level
        if (one.running === 0) one.status = 'done'
      }
    },

    finish() {
      if (this.stop) this.stop()
      this.stop = null
    },

    reset() {
      this.finish()
      this.$reset()
    },
  },
})
