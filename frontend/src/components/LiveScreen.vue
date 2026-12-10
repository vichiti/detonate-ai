<script setup>
// Screen 2: four helpers light up as the server's progress events arrive.
import { ref } from 'vue'
import { useCheckStore } from '../stores/check.js'
import HelperIcon from './HelperIcon.vue'

const store = useCheckStore()
const code = ref('')
const ICONS = { link: '🔗', bill: '🧾', contract: '📄', guardian: '🛡️' }
</script>

<template>
  <section class="flex flex-col gap-5" aria-live="polite">
    <h2 class="text-3xl font-bold">{{ $t('live.title') }}</h2>
    <p v-if="store.demo" data-test="demo-banner" class="rounded-2xl bg-violet-100 p-4 text-lg font-semibold text-violet-900">
      🎬 {{ $t('demo.banner') }}
    </p>

    <p class="rounded-2xl bg-white p-4 text-xl" data-test="found">
      <template v-if="store.found">
        🔎 {{ $t(`live.found.${store.found.kind}`, { n: store.found.links.length }, store.found.links.length) }}
      </template>
      <template v-else>⏳ {{ $t('live.reading') }}</template>
    </p>

    <div class="grid grid-cols-2 gap-4">
      <HelperIcon
        v-for="(helper, name) in store.helpers"
        :key="name"
        :name="name"
        :icon="ICONS[name]"
        :status="helper.status"
        :level="helper.level"
      />
    </div>

    <div v-if="store.hops.length" class="rounded-2xl bg-white p-4">
      <h3 class="mb-2 text-xl font-bold">{{ $t('live.hops') }}</h3>
      <ol class="flex flex-col gap-2" data-test="hops">
        <li v-for="hop in store.hops" :key="`${hop.item}-${hop.index}`" class="text-lg">
          <span class="font-semibold">{{ hop.index + 1 }}. {{ $t(`live.arrived.${hop.arrived_by}`) }}</span>
          <span class="block break-all text-base text-slate-500">{{ hop.url }}</span>
        </li>
      </ol>
    </div>

    <div v-if="store.error" role="alert" class="flex flex-col gap-4 rounded-2xl bg-amber-100 p-5 text-xl text-amber-900">
      {{ $t(store.error) }}
      <form v-if="store.error === 'errors.accessCode'" class="flex flex-col gap-3" @submit.prevent="store.submitAccessCode(code)">
        <label class="flex flex-col gap-2 font-semibold">
          {{ $t('access.label') }}
          <input v-model="code" data-test="access-code" type="password" autocomplete="off"
                 class="min-h-14 rounded-xl border-2 border-amber-400 bg-white px-4 text-xl" />
        </label>
        <button type="submit" :disabled="!code.trim()" class="min-h-14 rounded-2xl bg-slate-900 text-xl font-bold text-white disabled:opacity-40">
          {{ $t('access.submit') }}
        </button>
      </form>
      <button class="min-h-14 rounded-2xl bg-blue-700 text-xl font-bold text-white" @click="store.reset()">
        {{ $t('live.tryAgain') }}
      </button>
    </div>
  </section>
</template>
