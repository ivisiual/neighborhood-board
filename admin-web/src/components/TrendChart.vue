<script setup lang="ts">
import { computed } from 'vue'
import { formatCount } from '../metrics/format'

const props = defineProps<{
  rows: { day: string; value: number }[]
  unit: string
  emptyLabel: string
}>()

const max = computed(() => props.rows.reduce((peak, row) => Math.max(peak, row.value), 0))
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
  <div v-else class="dash-trend" aria-hidden="true">
    <div class="dash-axis">
      <span>{{ max ? formatCount(max) + unit : '' }}</span>
      <span>0</span>
    </div>
    <div class="dash-plot">
      <div v-for="row in rows" :key="row.day" class="dash-column" :title="`${row.day} · ${row.value}${unit}`">
        <span class="dash-bar" :style="{ height: max ? `${(row.value / max) * 100}%` : '0%' }"></span>
      </div>
      <div v-if="max === 0" class="dash-plot-note"><span>{{ emptyLabel }}</span></div>
    </div>
    <div class="dash-ticks">
      <span v-for="tick in ticks" :key="tick">{{ tick }}</span>
    </div>
  </div>
</template>
