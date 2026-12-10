<script setup>
// The uploaded PDF with boxes on the clauses and hidden text. Tap a box to read why.
// The file never leaves the browser again: PDF.js draws it from memory.
import { computed, nextTick, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { screenRect } from '../evidence.js'
import { drawPage, openPdf } from '../pdf.js'

const props = defineProps({
  file: { type: Object, required: true },
  boxes: { type: Array, required: true },
})
const { locale } = useI18n()

const pages = computed(() => [...new Set(props.boxes.map((b) => b.page))].sort((a, b) => a - b))
const scales = ref({}) // page -> CSS pixels per PDF point, once drawn
const failed = ref(false)
const chosen = ref(null)
const holder = ref(null)
const canvases = {}

onMounted(async () => {
  try {
    const pdf = await openPdf(props.file)
    await nextTick()
    const width = holder.value.clientWidth
    for (const page of pages.value) {
      scales.value = { ...scales.value, [page]: await drawPage(pdf, page, canvases[page], width) }
    }
  } catch {
    failed.value = true
  }
})

function boxesOn(page) {
  const scale = scales.value[page]
  if (!scale) return []
  return props.boxes.filter((b) => b.page === page).map((b) => ({ ...b, rect: screenRect(b.bbox, scale) }))
}
</script>

<template>
  <div ref="holder" data-test="viewer" class="flex w-full flex-col gap-4">
    <p v-if="failed" class="rounded-xl bg-amber-100 p-4 text-lg">{{ $t('viewer.failed') }}</p>

    <div v-for="page in pages" :key="page" class="flex flex-col gap-1">
      <p class="text-base font-semibold text-slate-600">{{ $t('viewer.page', { n: page }) }}</p>
      <div class="relative overflow-hidden rounded-lg border border-slate-300 bg-white shadow">
        <canvas :ref="(el) => (canvases[page] = el)" class="block" />
        <button
          v-for="box in boxesOn(page)"
          :key="box.id"
          type="button"
          :data-test="`box-${box.id}`"
          class="absolute rounded-sm"
          :class="[
            box.red ? 'border-red-600 bg-red-500/15' : 'border-amber-500 bg-amber-400/15',
            box.rect.tiny ? 'border-[3px] border-dashed' : 'border-[3px]',
            chosen?.id === box.id ? 'ring-4 ring-blue-500' : '',
          ]"
          :style="{ left: `${box.rect.left}px`, top: `${box.rect.top}px`,
                    width: `${box.rect.width}px`, height: `${box.rect.height}px` }"
          :aria-label="box.kind === 'clause' ? $t('result.clause', { n: box.clause.number || box.clause.clause_id }) : $t('viewer.hidden')"
          @click="chosen = box"
        />
      </div>
    </div>

    <div v-if="chosen" data-test="explanation" class="rounded-2xl border-4 bg-white p-4"
         :class="chosen.red ? 'border-red-600' : 'border-amber-500'">
      <template v-if="chosen.kind === 'clause'">
        <p class="text-xl font-bold">
          {{ $t('result.clause', { n: chosen.clause.number || chosen.clause.clause_id }) }}<template v-if="chosen.clause.title">: {{ chosen.clause.title }}</template>
        </p>
        <p class="text-lg">{{ locale === 'hi' ? chosen.clause.explanation.hi : chosen.clause.explanation.en }}</p>
      </template>
      <template v-else>
        <p class="text-xl font-bold">🕵️ {{ $t('viewer.hidden') }}</p>
        <p class="text-lg italic">“{{ chosen.hidden.text }}”</p>
        <p class="text-base text-slate-600">{{ chosen.hidden.kinds.map((k) => $t(`viewer.kinds.${k}`)).join(' · ') }}</p>
      </template>
    </div>
    <p v-else class="text-base text-slate-600">👆 {{ $t('viewer.tap') }}</p>
  </div>
</template>
