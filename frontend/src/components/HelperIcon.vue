<script setup>
// One helper on the live screen: waiting, working (pulsing), done (coloured by its level), or not needed.
defineProps({
  name: { type: String, required: true },
  icon: { type: String, required: true },
  status: { type: String, required: true },
  level: { type: String, default: null },
})

const DONE = {
  safe: 'bg-green-100 border-green-600 text-green-900',
  caution: 'bg-amber-100 border-amber-500 text-amber-900',
  danger: 'bg-red-100 border-red-600 text-red-900',
  block: 'bg-red-100 border-red-700 text-red-900',
}
const LOOK = {
  waiting: 'bg-white border-slate-200 text-slate-500',
  working: 'bg-blue-50 border-blue-500 text-blue-900 animate-pulse',
  skipped: 'bg-slate-50 border-slate-100 text-slate-400 opacity-50',
}
</script>

<template>
  <div
    :data-test="`helper-${name}`"
    :data-status="status"
    class="flex flex-col items-center gap-2 rounded-3xl border-4 p-4 text-center transition-all"
    :class="status === 'done' ? DONE[level] || DONE.safe : LOOK[status]"
  >
    <span class="text-5xl" aria-hidden="true">{{ icon }}</span>
    <span class="text-lg font-bold leading-tight">{{ $t(`live.helpers.${name}`) }}</span>
    <span class="text-base">
      <template v-if="status === 'done'">✓ {{ $t(`result.level.${level || 'safe'}`) }}</template>
      <template v-else>{{ $t(`live.status.${status}`) }}</template>
    </span>
  </div>
</template>
