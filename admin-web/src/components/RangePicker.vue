<script setup lang="ts">
import { ref } from 'vue'
import type { OrderSource } from '../metrics/window'
import { customRange, shiftDay, type DateRange, type RangeSelection, type WindowDays } from '../metrics/range'

const props = defineProps<{ selection: RangeSelection; displayed: DateRange | null; source: OrderSource }>()
const emit = defineEmits<{ select: [range: RangeSelection]; source: [value: OrderSource] }>()
const expanded = ref(typeof props.selection !== 'number')
const customButton = ref<HTMLButtonElement | null>(null)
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
    if (window.matchMedia('(max-width: 600px)').matches) {
      expanded.value = false
      customButton.value?.focus({ preventScroll: true })
    }
    emit('select', range)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '日期无效。'
  }
}
</script>

<template>
  <div class="metrics-range">
    <div class="metrics-picks">
      <label class="order-source"><span>订单来源</span>
        <select name="orderSource" :value="source" @change="changeSource">
          <option value="">全部来源</option><option value="manual">手动下单</option><option value="agent">智能下单</option>
        </select>
      </label>
      <div class="range-pick" role="group" aria-label="统计区间">
        <button type="button" data-range="7" :aria-pressed="selection === 7" @click="preset(7)">近 7 天</button>
        <button type="button" data-range="30" :aria-pressed="selection === 30" @click="preset(30)">近 30 天</button>
        <button ref="customButton" type="button" data-range="custom" :aria-pressed="typeof selection !== 'number'"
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
  :global(.metrics-toolbar) { flex-wrap: wrap; margin-bottom: 12px }
  .metrics-range { width: 100%; grid-template-columns: minmax(0, 1fr); justify-items: stretch }
  .metrics-picks { display: grid; grid-template-columns: clamp(96px, 28vw, 128px) minmax(0, 1fr); gap: 8px }
  .order-source span { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%) }
  .order-source select { width: 100%; padding: 4px 6px; min-height: 46px; border-radius: 9px }
  .range-pick { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 2px }
  .range-pick button { min-height: 38px; font-size: 13px; padding-inline: 2px }
  .range-pick button[aria-expanded="true"] { box-shadow: inset 0 0 0 1px var(--pine) }
  #custom-dates {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px;
    background: white; border: 1px solid var(--dash-line); border-radius: 12px; padding: 12px;
  }
  #custom-dates label { grid-template-columns: minmax(0, 1fr) }
  #custom-dates input { width: 100%; min-height: 42px; padding-inline: 6px }
  #custom-dates :is(button,p) { grid-column: 1 / -1 }
}
@media (max-width: 359px) {
  .range-pick button { font-size: 12px }
  #custom-dates { grid-template-columns: minmax(0, 1fr) }
  #custom-dates label { grid-template-columns: 6.5rem minmax(0, 1fr); align-items: center }
}
</style>
