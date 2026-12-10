<script setup>
// After a red verdict: did you already act? If yes, what to do now, step by step.
import { computed, ref, watch } from 'vue'
import { loadTicks, RESCUE_STEPS, saveTicks } from '../rescue.js'

const props = defineProps({ checkId: { type: String, required: true } })

const saved = loadTicks(props.checkId)
const answer = ref(saved.answer || null) // 'yes' | 'no' | null
const ticks = ref(saved.steps || {})

const done = computed(() => RESCUE_STEPS.filter((step) => ticks.value[step.id]).length)

watch([answer, ticks], () => saveTicks(props.checkId, { answer: answer.value, steps: ticks.value }), { deep: true })
</script>

<template>
  <section data-test="rescue" class="rounded-2xl border-4 border-red-600 bg-white p-5">
    <h3 class="text-2xl font-bold leading-snug">{{ $t('rescue.question') }}</h3>

    <div v-if="!answer" class="mt-4 grid grid-cols-2 gap-3">
      <button data-test="rescue-yes" class="min-h-16 rounded-2xl bg-red-600 text-2xl font-bold text-white active:bg-red-700"
              @click="answer = 'yes'">{{ $t('rescue.yes') }}</button>
      <button data-test="rescue-no" class="min-h-16 rounded-2xl bg-slate-200 text-2xl font-bold text-slate-900 active:bg-slate-300"
              @click="answer = 'no'">{{ $t('rescue.no') }}</button>
    </div>

    <div v-else-if="answer === 'no'" data-test="rescue-safe" class="mt-4 flex flex-col gap-3">
      <p class="rounded-2xl bg-green-100 p-4 text-xl text-green-900">✓ {{ $t('rescue.safe') }}</p>
      <button class="self-start text-lg font-semibold text-slate-700 underline" @click="answer = null">
        {{ $t('rescue.change') }}
      </button>
    </div>

    <div v-else class="mt-4 flex flex-col gap-4">
      <p class="text-xl font-semibold text-red-800">{{ $t('rescue.actNow') }}</p>
      <p data-test="rescue-progress" class="text-lg font-semibold" aria-live="polite">
        {{ $t('rescue.progress', { done, total: RESCUE_STEPS.length }) }}
      </p>

      <ol class="flex flex-col gap-3">
        <li v-for="(step, i) in RESCUE_STEPS" :key="step.id" :data-test="`step-${step.id}`"
            class="rounded-2xl border-2 p-4 transition-colors"
            :class="ticks[step.id] ? 'border-green-600 bg-green-50' : 'border-slate-200 bg-slate-50'">
          <label class="flex cursor-pointer items-start gap-4">
            <input v-model="ticks[step.id]" type="checkbox" :data-test="`tick-${step.id}`"
                   class="mt-1 size-8 shrink-0 accent-green-600" />
            <span class="flex flex-col gap-1">
              <span class="text-xl font-bold" :class="ticks[step.id] ? 'line-through decoration-2' : ''">
                {{ i + 1 }}. {{ $t(`rescue.steps.${step.id}.title`) }}
              </span>
              <span class="text-lg text-slate-700">{{ $t(`rescue.steps.${step.id}.how`) }}</span>
            </span>
          </label>

          <a v-if="step.phone" :href="`tel:${step.phone}`" data-test="call"
             class="mt-3 flex min-h-14 items-center justify-center gap-3 rounded-2xl bg-red-600 text-2xl font-bold text-white active:bg-red-700">
            📞 {{ $t('rescue.call') }} <span class="text-3xl tracking-wider">{{ step.phone }}</span>
          </a>
          <a v-if="step.url" :href="step.url" target="_blank" rel="noopener noreferrer" data-test="site"
             class="mt-3 flex min-h-14 items-center justify-center gap-2 break-all rounded-2xl bg-blue-700 px-3 text-xl font-bold text-white active:bg-blue-800">
            🌐 {{ step.site }}
          </a>
        </li>
      </ol>

      <p v-if="done === RESCUE_STEPS.length" data-test="rescue-done" class="rounded-2xl bg-green-100 p-4 text-xl font-semibold text-green-900">
        ✓ {{ $t('rescue.allDone') }}
      </p>
    </div>
  </section>
</template>
