<script setup>
// Where the link took us: one card per page, top to bottom, the dangerous one outlined red.
import { Handle, Position, VueFlow } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CARD, mapOf, shortUrl } from '../evidence.js'

const props = defineProps({ hops: { type: Array, required: true } })
const { t } = useI18n()

const map = computed(() => mapOf(props.hops, (how) => t(`map.move.${how}`)))
const box = ref(null)
const offset = ref(0) // centres the column of cards in whatever width the phone has
const enlarged = ref(null)

onMounted(() => {
  offset.value = Math.max(0, (box.value.clientWidth - CARD.width) / 2)
})
</script>

<template>
  <div ref="box" data-test="map" class="relative w-full" :style="{ height: `${map.height + 20}px` }">
    <VueFlow
      v-if="box"
      :nodes="map.nodes"
      :edges="map.edges"
      :default-viewport="{ x: offset, y: 10, zoom: 1 }"
      :nodes-draggable="false"
      :nodes-connectable="false"
      :elements-selectable="false"
      :pan-on-drag="false"
      :zoom-on-scroll="false"
      :zoom-on-pinch="false"
      :zoom-on-double-click="false"
      :prevent-scrolling="false"
    >
      <template #node-hop="{ data: hop }">
        <button
          type="button"
          :data-test="`hop-${hop.index}`"
          :data-danger="hop.danger || ''"
          class="flex flex-col gap-2 overflow-hidden rounded-2xl bg-white p-3 text-left shadow"
          :class="hop.danger ? 'border-[5px] border-red-600' : 'border-2 border-slate-300'"
          :style="{ width: `${CARD.width}px`, height: `${CARD.height}px` }"
          @click="hop.screenshot && (enlarged = hop)"
        >
          <Handle type="target" :position="Position.Top" :connectable="false" class="opacity-0" />
          <span class="flex items-center gap-2 text-base font-bold">
            <span class="flex size-7 shrink-0 items-center justify-center rounded-full text-white"
                  :class="hop.danger ? 'bg-red-600' : 'bg-slate-500'">{{ hop.index + 1 }}</span>
            <span class="truncate">{{ shortUrl(hop.url) }}</span>
          </span>
          <span v-if="hop.danger" class="text-base font-bold text-red-700">⚠ {{ $t(`map.danger.${hop.danger}`) }}</span>
          <img v-if="hop.screenshot" :src="`data:image/jpeg;base64,${hop.screenshot}`" :alt="hop.url"
               class="min-h-0 flex-1 rounded-lg border border-slate-200 object-cover object-top" />
          <span v-else class="flex flex-1 items-center justify-center rounded-lg bg-slate-100 p-2 text-center text-base text-slate-600">
            {{ $t('map.noPage') }}
          </span>
          <Handle type="source" :position="Position.Bottom" :connectable="false" class="opacity-0" />
        </button>
      </template>
    </VueFlow>

    <div v-if="enlarged" class="fixed inset-0 z-50 flex flex-col gap-3 bg-black/85 p-4" @click="enlarged = null">
      <p class="break-all text-base text-white">{{ enlarged.url }}</p>
      <img :src="`data:image/jpeg;base64,${enlarged.screenshot}`" :alt="enlarged.url"
           class="min-h-0 flex-1 rounded-lg object-contain" />
      <button class="min-h-14 rounded-2xl bg-white text-xl font-bold">{{ $t('map.close') }}</button>
    </div>
  </div>
</template>

<style>
.vue-flow__edge-textbg { fill: #f1f5f9; }
.vue-flow__edge-text { font-size: 15px; font-weight: 600; }
.vue-flow__edge-path { stroke: #64748b; }
</style>
