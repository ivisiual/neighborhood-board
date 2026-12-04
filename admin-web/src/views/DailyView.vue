<script setup lang="ts">
import { computed, onMounted } from 'vue'
import ActivityPanel from '../components/ActivityPanel.vue'
import RangePicker from '../components/RangePicker.vue'
import { formatCount, formatRate } from '../metrics/format'
import { periodLabel, type WindowDays } from '../metrics/range'
import { loadWindow, metricsWindow } from '../metrics/window'

onMounted(() => {
  void loadWindow(metricsWindow.days)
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

function select(days: WindowDays) {
  void loadWindow(days)
}
</script>

<template>
  <section class="ops-page">
    <div class="page-toolbar">
      <h1 tabindex="-1">每日明细</h1>
      <RangePicker :days="metricsWindow.days" @select="select" />
    </div>
    <div
      id="daily"
      :data-ready="ready ? 'true' : 'false'"
      :data-days="metricsWindow.days"
      :data-from="board?.from ?? ''"
      :data-to="board?.to ?? ''"
      :data-as-of="board?.asOf ?? ''"
    >
      <div v-if="metricsWindow.forbidden" class="dash-state" role="alert">
        {{ metricsWindow.forbidden }}
      </div>
      <div v-else-if="metricsWindow.boardError" class="dash-state" role="alert">
        <p>{{ metricsWindow.boardError }}</p>
        <button type="button" @click="select(metricsWindow.days)">重试</button>
      </div>
      <div v-else-if="!ready" class="dash-state" role="status">正在读取看板…</div>
      <template v-else>
        <p class="dash-period">{{ period }}</p>
        <section class="dash-card">
          <div class="dash-head">
            <h3>逐日明细</h3>
            <span class="dash-note">订单与去重活跃同一区间</span>
          </div>
          <div class="dash-table-scroll" tabindex="0" role="region" aria-label="逐日明细">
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
                  <td>{{ row.day }}</td>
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
          </div>
        </section>
        <ActivityPanel tables-open />
      </template>
    </div>
  </section>
</template>
