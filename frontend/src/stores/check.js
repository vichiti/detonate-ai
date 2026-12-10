import { defineStore } from 'pinia'
import { CheckError, followCheck, saveAccessCode, startCheck } from '../api.js'
import { demoForced, findRecording, preloadDemo, replay } from '../demo.js'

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
    input: null, // what was sent, to retry (access code) or replay (demo mode)
    demo: false, // true while showing a recorded check (offline demo mode)
  }),

  actions: {
    async check(input) {
      this.reset()
      this.input = input
      this.file = input.file || null
      this.screen = 'live'
      preloadDemo() // fetched early, so the recordings are here even if the network drops later
      if (demoForced() && (await this.playRecording())) return
      try {
        const job = await startCheck(input)
        this.stop = followCheck(job.events, (name, data) => this.handle(name, data))
      } catch (error) {
        const key = error instanceof CheckError ? error.key : 'errors.generic'
        if (key === 'errors.accessCode' || !(await this.playRecording())) this.error = key
      }
    },

    /** Offline demo mode: replay a recorded check of this demo sample. False if it isn't one. */
    async playRecording() {
      if (this.demo || !this.input) return false
      const events = await findRecording(this.input)
      if (!events) return false
      this.finish()
      Object.assign(this, { helpers: freshHelpers(), found: null, hops: [], error: null, demo: true })
      this.stop = replay(events, (name, data) => this.handle(name, data))
      return true
    },

    submitAccessCode(code) {
      saveAccessCode(code)
      return this.check(this.input)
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
        this.finish()
        this.playRecording().then((playing) => {
          if (!playing) this.error = 'live.failed'
        })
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
