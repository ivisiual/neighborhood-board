<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { formatCount } from '../metrics/format'

const props = defineProps<{
  rows: { day: string; value: number }[]
  unit: string
  emptyLabel: string
}>()

const max = computed(() => props.rows.reduce((peak, row) => Math.max(peak, row.value), 0))
const selected = ref<number | null>(null)
const detail = computed(() => selected.value === null ? undefined : props.rows[selected.value])
watch(() => props.rows, () => { selected.value = null })
const ticks = computed(() => {
  if (!props.rows.length) return []
  const last = props.rows.length - 1
  const indexes = new Set([0, Math.floor(last / 2), last])
  return [...indexes].sort((left, right) => left - right).map(index => {
    const day = props.rows[index]?.day ?? ''
    return day.slice(5).replace('-', '/')
  })
})
</script>

<template>
  <div v-if="!rows.length" class="dash-note">暂无每日数据</div>
  <div v-else class="dash-trend">
    <div class="dash-axis" aria-hidden="true">
      <span>{{ max ? formatCount(max) + unit : '' }}</span>
      <span>0</span>
    </div>
    <div class="dash-plot" @keydown.esc="selected = null">
      <div v-for="(row, index) in rows" :key="row.day" class="dash-column" :title="`${row.day} · ${row.value}${unit}`">
        <span class="dash-bar" :style="{ height: max ? `${(row.value / max) * 100}%` : '0%' }"></span>
        <button v-if="max" type="button" class="trend-hit" :aria-pressed="selected === index"
          :aria-label="row.day + '，' + formatCount(row.value) + unit" @click="selected = selected === index ? null : index"></button>
      </div>
      <output v-if="detail" class="trend-detail" :class="{ right: (selected ?? 0) < rows.length / 2 }">
        {{ detail.day }} · {{ formatCount(detail.value) }} {{ unit }}
      </output>
      <div v-if="max === 0" class="dash-plot-note"><span>{{ emptyLabel }}</span></div>
    </div>
    <div class="dash-ticks" aria-hidden="true">
      <span v-for="tick in ticks" :key="tick">{{ tick }}</span>
    </div>
  </div>
</template>

<style scoped>
.trend-hit, .trend-detail { display: none }
@media (max-width: 600px) {
  .dash-plot { position: relative }
  .trend-hit { display: block; position: absolute; inset: 0; width: 100%; padding: 0; border: none; background: transparent }
  .trend-hit[aria-pressed="true"] { background: #36705018; box-shadow: inset 0 -3px var(--pine) }
  .trend-detail {
    display: block; position: absolute; top: 5px; left: 4px; max-width: 80%; pointer-events: none;
    padding: 6px 10px; font-size: 13px; color: white; background: var(--deep); border-radius: 8px;
  }
  .trend-detail.right { left: auto; right: 4px }
}
</style>
