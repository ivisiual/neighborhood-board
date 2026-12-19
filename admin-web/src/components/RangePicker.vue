<script setup lang="ts">
import { ref } from 'vue'
import type { OrderSource } from '../metrics/window'
import { customRange, shiftDay, type DateRange, type RangeSelection, type WindowDays } from '../metrics/range'

const props = defineProps<{ selection: RangeSelection; displayed: DateRange | null; source: OrderSource }>()
const emit = defineEmits<{ select: [range: RangeSelection]; source: [value: OrderSource] }>()
const expanded = ref(typeof props.selection !== 'number')
const from = ref('')
const through = ref('')
const error = ref('')

function fillDates() {
  const range = typeof props.selection === 'number' ? props.displayed : props.selection
  if (range) {
    from.value = range.from
    through.value = shiftDay(range.to, -1)
  }
}
if (expanded.value) fillDates()

function toggle() {
  expanded.value = !expanded.value
  error.value = ''
  if (expanded.value) fillDates()
}

function preset(days: WindowDays) {
  expanded.value = false
  error.value = ''
  emit('select', days)
}

function changeSource(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  if (value === '' || value === 'manual' || value === 'agent') emit('source', value)
}
function apply() {
  try {
    const range = customRange(from.value, through.value)
    error.value = ''
    emit('select', range)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '日期无效。'
  }
}
</script>

<template>
  <div class="metrics-range">
    <div class="metrics-picks">
      <label class="order-source">订单来源
        <select name="orderSource" :value="source" @change="changeSource">
          <option value="">全部来源</option><option value="manual">手动下单</option><option value="agent">智能下单</option>
        </select>
      </label>
      <div class="range-pick" role="group" aria-label="统计区间">
        <button type="button" data-range="7" :aria-pressed="selection === 7" @click="preset(7)">近 7 天</button>
        <button type="button" data-range="30" :aria-pressed="selection === 30" @click="preset(30)">近 30 天</button>
        <button type="button" data-range="custom" :aria-pressed="typeof selection !== 'number'"
          :aria-expanded="expanded" aria-controls="custom-dates" @click="toggle">自选日期</button>
      </div>
    </div>
    <form v-if="expanded" id="custom-dates" aria-label="按北京时间选择统计日期" @submit.prevent="apply">
      <label>开始日期<input v-model="from" name="from" type="date" required></label>
      <label>结束日期（含）<input v-model="through" name="through" type="date" required></label>
      <button type="submit" class="op-primary">查询</button>
      <p v-if="error" role="alert">{{ error }}</p>
    </form>
  </div>
</template>

<style scoped>
.metrics-picks, .order-source { display: flex; flex-wrap: wrap; align-items: center; gap: 8px }
.order-source { font-size: 14px }
.order-source select { min-height: 36px; padding: 4px 8px; border: 1px solid var(--line); border-radius: 6px; background: white; color: var(--fg) }
.metrics-range { display: grid; justify-items: end; min-width: 0; gap: 8px; }
#custom-dates { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; justify-content: flex-end; }
#custom-dates label { display: grid; gap: 4px; min-width: 0; font-size: 13px; color: var(--fg); }
#custom-dates input { max-width: 100%; min-height: 36px; }
#custom-dates p { width: 100%; margin: 0; color: #903b2b; font-size: 13px; }
@media (max-width: 600px) {
  :global(.metrics-toolbar) { flex-wrap: wrap; }
  .metrics-range { width: 100%; justify-items: start; }
  .metrics-picks { width: 100%; gap: 4px; justify-content: space-between }
  .order-source { gap: 4px }
  .order-source select { padding: 4px; min-height: 42px }
  .range-pick { flex: 1 }
  .range-pick button { flex: 1; padding-inline: 6px }
  #custom-dates { width: 100%; justify-content: flex-start; }
  #custom-dates label { flex: 1 1 145px; grid-template-columns: minmax(0, 1fr); }
  #custom-dates input { width: 100%; min-height: 42px; }
}
</style>
