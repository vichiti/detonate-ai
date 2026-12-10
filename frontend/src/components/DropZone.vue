<script setup>
// Screen 1: paste a message or link, or choose a photo / PDF.
import { computed, ref } from 'vue'
import { FILE_TYPES, MAX_BYTES, MAX_TEXT } from '../api.js'
import { SAMPLES, loadSample } from '../samples.js'

const emit = defineEmits(['check'])

const text = ref('')
const file = ref(null)
const problem = ref(null) // an i18n key
const dragging = ref(false)
const picker = ref(null)

const ready = computed(() => !problem.value && (file.value || text.value.trim()))

function chooseFile(chosen) {
  if (!chosen) return
  problem.value = null
  if (!FILE_TYPES.includes(chosen.type)) {
    problem.value = 'drop.wrongType'
    return
  }
  if (chosen.size > MAX_BYTES) {
    problem.value = 'drop.tooBig'
    return
  }
  file.value = chosen
  text.value = ''
}

function onText() {
  problem.value = text.value.length > MAX_TEXT ? 'drop.tooLong' : null
}

function onDrop(event) {
  dragging.value = false
  const dropped = event.dataTransfer.files[0]
  if (dropped) chooseFile(dropped)
  else {
    text.value = event.dataTransfer.getData('text') || text.value
    onText()
  }
}

function onPaste(event) {
  const pasted = [...(event.clipboardData?.files || [])][0]
  if (pasted) {
    event.preventDefault()
    chooseFile(pasted)
  }
}

function removeFile() {
  file.value = null
  if (picker.value) picker.value.value = ''
}

async function trySample(sample) {
  problem.value = null
  try {
    const loaded = await loadSample(sample)
    if (loaded.file) chooseFile(loaded.file)
    else {
      removeFile()
      text.value = loaded.text
    }
  } catch {
    problem.value = 'drop.sampleFailed'
  }
}

function submit() {
  if (!ready.value) return
  emit('check', file.value ? { file: file.value } : { text: text.value.trim() })
}
</script>

<template>
  <form class="flex flex-col gap-5" @submit.prevent="submit">
    <div
      data-test="zone"
      class="flex flex-col gap-4 rounded-3xl border-4 border-dashed p-5 transition-colors"
      :class="dragging ? 'border-blue-500 bg-blue-50' : 'border-slate-300 bg-white'"
      @dragover.prevent="dragging = true"
      @dragleave="dragging = false"
      @drop.prevent="onDrop"
      @paste="onPaste"
    >
      <p v-if="dragging" class="py-16 text-center text-2xl font-semibold text-blue-700">{{ $t('drop.dropHere') }}</p>

      <template v-else-if="file">
        <div class="flex items-center justify-between gap-3 rounded-2xl bg-slate-100 p-4 text-lg">
          <span class="break-all">📎 {{ $t('drop.chosen', { name: file.name }) }}</span>
          <button type="button" class="min-h-12 shrink-0 rounded-xl px-4 font-semibold text-slate-700 underline"
                  @click="removeFile">{{ $t('drop.remove') }}</button>
        </div>
      </template>

      <template v-else>
        <textarea
          v-model="text"
          data-test="text"
          rows="6"
          :placeholder="$t('drop.placeholder')"
          class="w-full resize-none rounded-2xl bg-slate-50 p-4 text-xl leading-relaxed outline-none focus:ring-4 focus:ring-blue-200"
          @input="onText"
        />
        <p class="text-center text-lg text-slate-500">{{ $t('drop.or') }}</p>
        <label
          class="flex min-h-16 cursor-pointer items-center justify-center gap-3 rounded-2xl bg-slate-100 px-4 text-xl font-semibold text-slate-800 active:bg-slate-200"
        >
          📷 {{ $t('drop.choose') }}
          <input
            ref="picker"
            data-test="file"
            type="file"
            class="sr-only"
            accept="image/png,image/jpeg,application/pdf"
            @change="chooseFile($event.target.files[0])"
          />
        </label>
      </template>
    </div>

    <p v-if="problem" role="alert" class="rounded-2xl bg-amber-100 p-4 text-lg text-amber-900">{{ $t(problem) }}</p>

    <button
      type="submit"
      data-test="check"
      :disabled="!ready"
      class="min-h-16 rounded-2xl bg-blue-700 text-2xl font-bold text-white shadow-lg active:bg-blue-800 disabled:bg-slate-300 disabled:shadow-none"
    >
      {{ $t('drop.check') }}
    </button>
    <p class="text-center text-base text-slate-500">🔒 {{ $t('drop.privacy') }}</p>

    <section class="flex flex-col gap-3 rounded-2xl bg-slate-100 p-4" data-test="samples">
      <p class="text-lg font-semibold text-slate-700">🧪 {{ $t('drop.samples') }}</p>
      <div class="flex flex-wrap gap-2">
        <button
          v-for="sample in SAMPLES"
          :key="sample.id"
          type="button"
          :data-test="`sample-${sample.id}`"
          class="min-h-12 rounded-xl border-2 border-slate-300 bg-white px-4 text-base font-semibold text-slate-800 active:bg-slate-200"
          @click="trySample(sample)"
        >
          {{ $t(`drop.sample.${sample.id}`) }}
        </button>
      </div>
    </section>
  </form>
</template>
