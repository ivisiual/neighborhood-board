<script setup lang="ts">
import { computed, onMounted } from 'vue'
import ActivityPanel from '../components/ActivityPanel.vue'
import MetricScroller from '../components/MetricScroller.vue'
import RangePicker from '../components/RangePicker.vue'
import { formatCount, formatRate } from '../metrics/format'
import { periodLabel, type RangeSelection } from '../metrics/range'
import { loadWindow, metricsWindow } from '../metrics/window'

onMounted(() => {
  void loadWindow()
})

const board = computed(() => metricsWindow.board)
const ready = computed(() => Boolean(board.value) && !metricsWindow.loading)
const period = computed(() => {
  const source = metricsWindow.events ?? board.value
  return source ? periodLabel(source.from, source.to, source.asOf) : ''
})

const rows = computed(() => {
  const orders = board.value?.daily ?? []
  const events = new Map((metricsWindow.events?.daily ?? []).map(day => [day.day, day]))
  const eventsReady = Boolean(metricsWindow.events)
  return orders.map(day => {
    const event = events.get(day.day)
    return {
      day: day.day,
      submittedOrders: day.submittedOrders,
      submittedQty: day.submittedQty,
      activeMembers: event ? event.activeMembers : null,
      ruleAnswers: event ? event.ruleAnswers : null,
      citedRuleAnswers: event ? event.citedRuleAnswers : null,
      citationRate: eventsReady ? (event ? event.citationRate : null) : undefined,
    }
  })
})

function cell(value: number | null | undefined, rate = false): string {
  if (value === undefined) return '—'
  if (rate) return formatRate(value)
  if (value === null) return '—'
  return formatCount(value)
}

function select(range?: RangeSelection) {
  void loadWindow(range)
}
</script>

<template>
  <section class="ops-page">
    <div class="page-toolbar metrics-toolbar">
      <h1 tabindex="-1">每日明细</h1>
      <RangePicker :selection="metricsWindow.selection" :displayed="board" :source="metricsWindow.source"
        @select="select" @source="loadWindow(metricsWindow.selection, $event)" />
    </div>
    <div
      id="daily"
      :data-ready="ready ? 'true' : 'false'"
      :data-days="typeof metricsWindow.selection === 'number' ? metricsWindow.selection : 'custom'"
      :data-from="board?.from ?? ''"
      :data-to="board?.to ?? ''"
      :data-order-source="metricsWindow.source"
      :data-as-of="board?.asOf ?? ''"
    >
      <div v-if="metricsWindow.forbidden" class="dash-state" role="alert">
        {{ metricsWindow.forbidden }}
      </div>
      <div v-else-if="metricsWindow.boardError" class="dash-state" role="alert">
        <p>{{ metricsWindow.boardError }}</p>
        <button type="button" @click="select()">重试</button>
      </div>
      <div v-else-if="!ready" class="dash-state" role="status">正在读取看板…</div>
      <template v-else>
        <p class="dash-period">{{ period }}</p>
        <section class="dash-card">
          <div class="dash-head">
            <h3>逐日明细</h3>
            <span class="dash-note">订单和份数按来源筛选，住户活跃和规则咨询按全小区统计。</span>
          </div>
          <MetricScroller label="逐日明细" :groups="['订单与活跃', '规则问答']">
            <table id="daily-table" aria-label="逐日明细">
              <thead>
                <tr>
                  <th scope="col">日期</th>
                  <th scope="col">提交订单</th>
                  <th scope="col">预订份数</th>
                  <th scope="col">活跃住户</th>
                  <th scope="col">规则咨询</th>
                  <th scope="col">有据回答</th>
                  <th scope="col">引用率</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in rows" :key="row.day">
                  <th scope="row">{{ row.day }}</th>
                  <td>{{ formatCount(row.submittedOrders) }}</td>
                  <td>{{ formatCount(row.submittedQty) }}</td>
                  <td>{{ cell(row.activeMembers) }}</td>
                  <td>{{ cell(row.ruleAnswers) }}</td>
                  <td>{{ cell(row.citedRuleAnswers) }}</td>
                  <td :data-rate="row.citationRate === undefined ? 'missing' : row.citationRate === null ? 'empty' : 'value'">
                    {{ cell(row.citationRate, true) }}
                  </td>
                </tr>
              </tbody>
            </table>
          </MetricScroller>
        </section>
        <ActivityPanel tables-open />
      </template>
    </div>
  </section>
</template>

<style scoped>
#daily-table { border-collapse: separate; border-spacing: 0 }
#daily-table thead th { z-index: 1 }
#daily-table th:first-child { position: sticky; left: 0; background: white }
#daily-table thead th:first-child { z-index: 2 }
#daily-table tbody th { top: auto; color: inherit; font-weight: inherit }
@media (max-width: 600px) {
  .metric-scroller { --date-width: 80px }
  #daily .dash-period { margin: 0 0 10px; text-wrap: balance }
  #daily-table :is(th,td) { padding: 10px 3px; text-align: right }
  #daily-table thead th { background: #f1f5ef }
  #daily-table th:first-child { text-align: left }
  #daily-table td { font-size: 13px }
}
</style>
