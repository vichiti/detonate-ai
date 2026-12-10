<script setup>
import { useI18n } from 'vue-i18n'
import DropZone from './components/DropZone.vue'
import LiveScreen from './components/LiveScreen.vue'
import ResultScreen from './components/ResultScreen.vue'
import { setLanguage } from './i18n/index.js'
import { useCheckStore } from './stores/check.js'

const store = useCheckStore()
const i18n = { global: useI18n({ useScope: 'global' }) }

function toggleLanguage() {
  setLanguage(i18n, i18n.global.locale.value === 'en' ? 'hi' : 'en')
}
</script>

<template>
  <div class="min-h-screen bg-slate-100 text-slate-900">
    <header class="sticky top-0 z-10 flex items-center justify-between bg-slate-900 px-4 py-3 text-white">
      <button class="flex items-center gap-2 text-xl font-bold" @click="store.reset()">🛡️ {{ $t('app.name') }}</button>
      <button
        data-test="language"
        class="min-h-12 rounded-xl border-2 border-white/40 px-4 text-lg font-semibold active:bg-white/10"
        @click="toggleLanguage"
      >
        {{ $t('app.language') }}
      </button>
    </header>

    <main class="mx-auto flex max-w-xl flex-col gap-5 px-4 py-6 text-lg">
      <p v-if="store.screen === 'drop'" class="text-center text-2xl font-semibold">{{ $t('app.tagline') }}</p>
      <DropZone v-if="store.screen === 'drop'" @check="store.check($event)" />
      <LiveScreen v-else-if="store.screen === 'live'" />
      <ResultScreen v-else />
    </main>
  </div>
</template>
