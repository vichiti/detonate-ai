<script setup>
// Screen 3: one big light, one plain sentence, and the reasons.
import { computed, defineAsyncComponent } from 'vue'
import { useI18n } from 'vue-i18n'
import { documentBoxes, hopsByLink } from '../evidence.js'
import { useCheckStore } from '../stores/check.js'
import RescueChecklist from './RescueChecklist.vue'

// Loaded only when a result needs them (PDF.js is large), so the first screen stays fast on a phone.
const DocumentViewer = defineAsyncComponent(() => import('./DocumentViewer.vue'))
const RedirectMap = defineAsyncComponent(() => import('./RedirectMap.vue'))

const store = useCheckStore()
const { locale, te } = useI18n()

const verdict = computed(() => store.verdict)
const LIGHT = {
  green: 'bg-green-600 shadow-green-300',
  amber: 'bg-amber-500 shadow-amber-300',
  red: 'bg-red-600 shadow-red-300',
}
const SYMBOL = { safe: '✓', caution: '!', danger: '✕', block: '✕' }
const DOT = { safe: 'bg-green-600', caution: 'bg-amber-500', danger: 'bg-red-600', block: 'bg-red-700' }

const headline = computed(() => (locale.value === 'hi' ? verdict.value.headline_hi : verdict.value.headline_en))
const ruleReasons = computed(() => verdict.value.reasons.filter((r) => r.source !== 'ai'))
const aiReasons = computed(() => verdict.value.reasons.filter((r) => r.source === 'ai'))
const evidence = (type) => verdict.value.evidence.filter((e) => e.type === type)
const maps = computed(() => hopsByLink(verdict.value.evidence))
const boxes = computed(() => documentBoxes(verdict.value.evidence))
const showDocument = computed(() => store.file?.type === 'application/pdf' && boxes.value.length > 0)
const clauses = computed(() => evidence('clause'))
const qrPayees = computed(() => evidence('qr').map((q) => q.upi).filter(Boolean))

function title(reason) {
  const key = `reasons.${reason.code}`
  return te(key) ? key : null
}
</script>

<template>
  <section class="flex flex-col gap-6">
    <p v-if="store.demo" data-test="demo-banner" class="rounded-2xl bg-violet-100 p-4 text-lg font-semibold text-violet-900">
      🎬 {{ $t('demo.banner') }}
    </p>
    <div class="flex flex-col items-center gap-4 pt-2">
      <div
        data-test="light"
        :data-colour="verdict.colour"
        class="flex size-56 flex-col items-center justify-center rounded-full text-white shadow-2xl"
        :class="LIGHT[verdict.colour]"
        role="img"
        :aria-label="$t(`result.level.${verdict.level}`)"
      >
        <span class="text-7xl font-black leading-none" aria-hidden="true">{{ SYMBOL[verdict.level] }}</span>
        <span class="mt-2 text-3xl font-black tracking-wide">{{ $t(`result.level.${verdict.level}`) }}</span>
      </div>
      <p data-test="headline" class="text-center text-2xl font-bold leading-snug">{{ headline }}</p>
    </div>

    <RescueChecklist v-if="['danger', 'block'].includes(verdict.level)" :check-id="verdict.id" />

    <div v-if="ruleReasons.length" class="rounded-2xl bg-white p-5">
      <h3 class="mb-3 text-2xl font-bold">{{ $t('result.why') }}</h3>
      <ul class="flex flex-col gap-4" data-test="reasons">
        <li v-for="reason in ruleReasons" :key="`${reason.item}-${reason.code}`" class="flex gap-3">
          <span class="mt-2 size-4 shrink-0 rounded-full" :class="DOT[reason.level]" aria-hidden="true" />
          <div>
            <p class="text-xl font-semibold">{{ title(reason) ? $t(title(reason)) : reason.detail }}</p>
            <p v-if="title(reason)" class="text-base text-slate-600">{{ reason.detail }}</p>
          </div>
        </li>
      </ul>
    </div>

    <div v-if="clauses.length" class="rounded-2xl bg-white p-5">
      <h3 class="mb-3 text-2xl font-bold">📄 {{ $t('result.clauses') }}</h3>
      <ul class="flex flex-col gap-4" data-test="clauses">
        <li v-for="clause in clauses" :key="clause.clause_id" class="rounded-xl bg-slate-50 p-4">
          <p class="text-xl font-semibold">
            {{ $t('result.clause', { n: clause.number || clause.clause_id }) }}<template v-if="clause.title">: {{ clause.title }}</template>
          </p>
          <p class="text-lg">{{ locale === 'hi' ? clause.explanation.hi : clause.explanation.en }}</p>
        </li>
      </ul>
    </div>

    <div v-if="qrPayees.length" class="rounded-2xl bg-white p-5">
      <h3 class="mb-2 text-2xl font-bold">🔳 {{ $t('result.qr') }}</h3>
      <p v-for="upi in qrPayees" :key="upi.pa" class="text-xl">
        <strong>{{ upi.pn || upi.pa }}</strong> <span class="block break-all text-base text-slate-600">{{ upi.pa }}</span>
      </p>
    </div>

    <div v-if="aiReasons.length" class="rounded-2xl bg-white p-5">
      <h3 class="mb-3 text-xl font-bold">🤖 {{ $t('result.aiNoticed') }}</h3>
      <ul class="flex list-disc flex-col gap-2 pl-6 text-lg text-slate-700">
        <li v-for="reason in aiReasons" :key="reason.detail">{{ reason.detail }}</li>
      </ul>
    </div>

    <div v-for="(hops, link) in maps" :key="link" class="rounded-2xl bg-white p-5">
      <h3 class="mb-3 text-2xl font-bold">🗺️ {{ $t('map.title') }}</h3>
      <RedirectMap :hops="hops" />
    </div>

    <div v-if="showDocument" class="rounded-2xl bg-white p-5">
      <h3 class="mb-3 text-2xl font-bold">🔍 {{ $t('viewer.title') }}</h3>
      <DocumentViewer :file="store.file" :boxes="boxes" />
    </div>

    <button
      data-test="again"
      class="min-h-16 rounded-2xl bg-blue-700 text-2xl font-bold text-white shadow-lg active:bg-blue-800"
      @click="store.reset()"
    >
      {{ $t('result.again') }}
    </button>
  </section>
</template>
