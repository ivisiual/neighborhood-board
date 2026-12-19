<script setup lang="ts">
import { ref, useId } from 'vue'

defineProps<{ label: string; groups: [string, string] }>()
const regionId = useId()
const region = ref<HTMLDivElement | null>(null)
const current = ref(0)

function sync() {
  const box = region.value
  if (box) current.value = box.scrollLeft > (box.scrollWidth - box.clientWidth) / 2 ? 1 : 0
}

function show(index: number) {
  const box = region.value
  if (!box) return
  box.scrollTo({
    left: index ? box.scrollWidth : 0,
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
  })
}
</script>

<template>
  <div class="metric-scroller">
    <div class="metric-groups" role="group" :aria-label="label + '指标分组'">
      <button v-for="(group, index) in groups" :key="group" type="button"
        :aria-controls="regionId" :aria-pressed="current === index" @click="show(index)">{{ group }}</button>
    </div>
    <div :id="regionId" ref="region" class="dash-table-scroll" tabindex="0" role="region"
      :aria-label="label" @scroll.passive="sync">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.metric-groups { display: none }
@media (max-width: 600px) {
  .metric-groups { display: flex; gap: 4px; padding: 3px; margin-bottom: 10px; border-radius: 10px; background: #edf1e9 }
  .metric-groups button {
    flex: 1; min-height: 40px; padding: 4px; border: 0; border-radius: 7px;
    color: var(--dash-muted); background: transparent; font-size: 13px; font-weight: 600;
  }
  .metric-groups button[aria-pressed="true"] { color: var(--pine); background: white; box-shadow: 0 1px 4px #1c3f291c }
  .dash-table-scroll {
    scroll-snap-type: x mandatory;
    scroll-padding-left: var(--date-width);
  }
  /* Each page shows the same pinned date plus half the data columns. */
  .metric-scroller .dash-table-scroll :deep(table) {
    width: calc(200% - var(--date-width)); min-width: 0; table-layout: fixed;
  }
  .dash-table-scroll :deep(thead th:first-child) { width: var(--date-width) }
  .dash-table-scroll :deep(thead th:nth-child(2)) { scroll-snap-align: none start }
  .dash-table-scroll :deep(thead th:last-child) { scroll-snap-align: none end }
  .dash-table-scroll :deep(td) { white-space: normal; overflow-wrap: anywhere; text-align: right }
  .dash-table-scroll :deep(th:first-child) { box-shadow: 1px 0 var(--dash-line) }
}
</style>
