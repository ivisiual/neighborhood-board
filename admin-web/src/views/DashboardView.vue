<script setup lang="ts">
import { computed, onMounted } from 'vue'
import ActivityPanel from '../components/ActivityPanel.vue'
import RangePicker from '../components/RangePicker.vue'
import TrendChart from '../components/TrendChart.vue'
import { formatCount, formatRate, sourceLabel } from '../metrics/format'
import { periodLabel, type RangeSelection } from '../metrics/range'
import { loadWindow, metricsWindow } from '../metrics/window'
import { can } from '../session/session'

onMounted(() => {
  void loadWindow()
})

const board = computed(() => metricsWindow.board)
const ready = computed(() => Boolean(board.value) && !metricsWindow.loading)
const period = computed(() => board.value ? periodLabel(board.value.from, board.value.to, board.value.asOf) : '')
const trend = computed(() => board.value?.daily.map(day => ({ day: day.day, value: day.submittedOrders })) ?? [])
const denied = computed(() => !can('metrics.read') || Boolean(metricsWindow.forbidden))

const cards = computed(() => {
  const item = board.value
  if (!item) return []
  return [
    { key: 'submittedOrders', label: '提交订单', value: formatCount(item.submittedOrders), unit: '单', note: '含后续取消的订单' },
    { key: 'submittedQty', label: '预订份数', value: formatCount(item.submittedQty), unit: '份', note: '按提交订单汇总' },
    {
      key: 'draftConversion',
      label: '草稿转化率',
      value: formatRate(item.draftConversion),
      unit: '',
      note: `${formatCount(item.convertedDrafts)} 个已提交 / ${formatCount(item.createdDrafts)} 个草稿`,
    },
    { key: 'pendingMembers', label: '待审核住户', value: formatCount(item.pendingMembers), unit: '人', note: '当前待处理申请' },
  ]
})

function select(range?: RangeSelection) {
  void loadWindow(range)
}
</script>

<template>
  <section class="ops-page">
    <div class="page-toolbar metrics-toolbar">
      <h1 tabindex="-1">运营看板</h1>
      <RangePicker :selection="metricsWindow.selection" :displayed="board" :source="metricsWindow.source"
        @select="select" @source="loadWindow(metricsWindow.selection, $event)" />
    </div>
    <div
      id="board"
      :data-ready="ready ? 'true' : 'false'"
      :data-days="typeof metricsWindow.selection === 'number' ? metricsWindow.selection : 'custom'"
      :data-from="board?.from ?? ''"
      :data-to="board?.to ?? ''"
      :data-order-source="metricsWindow.source"
      :data-as-of="board?.asOf ?? ''"
    >
      <div v-if="denied" class="dash-state" role="alert">{{ metricsWindow.forbidden || '缺少所需权限' }}</div>
      <div v-else-if="metricsWindow.boardError" class="dash-state" role="alert">
        <p>{{ metricsWindow.boardError }}</p>
        <button type="button" @click="select()">重试</button>
      </div>
      <div v-else-if="!ready" class="dash-state" role="status">正在读取看板…</div>
      <template v-else-if="board">
        <p class="dash-period">{{ period }}</p>
        <div class="dash-kpis">
          <article v-for="card in cards" :key="card.key" class="dash-kpi" :data-metric="card.key">
            <dl>
              <dt :title="card.note">{{ card.label }}</dt>
              <dd><span class="kpi-value">{{ card.value }}</span><small v-if="card.unit">{{ card.unit }}</small></dd>
            </dl>
            <span class="dash-note" :class="{ 'conversion-note': card.key === 'draftConversion' }">{{ card.note }}</span>
            <span v-if="card.key === 'draftConversion'" class="dash-note conversion-short">
              提交 {{ formatCount(board.convertedDrafts) }} / 草稿 {{ formatCount(board.createdDrafts) }}
            </span>
            <RouterLink v-if="card.key === 'pendingMembers' && can('members.read')" class="pending-link"
              :to="{ name: 'members' }" aria-label="查看待审核住户">›</RouterLink>
          </article>
        </div>
        <div class="dash-split">
          <section class="dash-card">
            <div class="dash-head">
              <h3>订单趋势</h3>
              <span class="dash-note">按提交日期统计</span>
            </div>
            <TrendChart :rows="trend" unit="单" empty-label="所选时段没有提交订单" />
            <details class="dash-detail">
              <summary>订单每日明细</summary>
              <div class="dash-table-scroll" tabindex="0" role="region" aria-label="订单每日明细">
                <table aria-label="订单每日明细">
                  <thead>
                    <tr>
                      <th scope="col">日期</th>
                      <th scope="col">提交订单</th>
                      <th scope="col">预订份数</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="day in board.daily" :key="day.day">
                      <td>{{ day.day }}</td>
                      <td>{{ formatCount(day.submittedOrders) }}</td>
                      <td>{{ formatCount(day.submittedQty) }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </details>
          </section>
          <section class="dash-card">
            <div class="dash-head">
              <h3>订单来源</h3>
              <span class="dash-note">占当前筛选结果的比例</span>
            </div>
            <template v-for="row in board.sources" :key="row.source">
              <div class="dash-source-line" :data-source="row.source">
                <span>{{ sourceLabel(row.source) }}</span>
                <span class="source-figure">{{ formatCount(row.submittedOrders) }} 单 · {{ formatRate(row.share) }}</span>
              </div>
              <div class="dash-meter" :class="{ agent: row.source === 'agent' }" aria-hidden="true">
                <i :style="{ width: row.share == null ? '0%' : `${row.share * 100}%` }"></i>
              </div>
            </template>
          </section>
        </div>
        <ActivityPanel />
      </template>
    </div>
  </section>
</template>
