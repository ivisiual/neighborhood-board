<script setup lang="ts">
import { computed } from 'vue'
import { aggregateRate, eventLabel, formatCount, formatRate } from '../metrics/format'
import { loadWindow, metricsWindow } from '../metrics/window'
import TrendChart from './TrendChart.vue'

defineProps<{ tablesOpen?: boolean }>()

const events = computed(() => metricsWindow.events)
const cited = computed(() => events.value?.daily.reduce((sum, day) => sum + day.citedRuleAnswers, 0) ?? 0)
const turns = computed(() => events.value?.daily.reduce((sum, day) => sum + day.ruleAnswers, 0) ?? 0)
const trend = computed(() => events.value?.daily.map(day => ({ day: day.day, value: day.activeMembers })) ?? [])

function retry() {
  void loadWindow(metricsWindow.days)
}
</script>

<template>
  <div id="events">
    <div v-if="metricsWindow.eventsError" class="dash-state" role="alert">
      <p>{{ metricsWindow.eventsError }}</p>
      <button type="button" @click="retry">重试</button>
    </div>
    <section v-else-if="events" class="dash-card">
      <div class="dash-head">
        <h3>住户活跃趋势</h3>
        <span class="dash-note">每日按住户去重</span>
      </div>
      <div class="dash-summary">
        <span class="dash-note">规则咨询<strong>{{ formatCount(turns) }} 次</strong></span>
        <span class="dash-note">有据回答<strong>{{ formatCount(cited) }} 次</strong></span>
        <span class="dash-note">规则引用率<strong data-citation="summary">{{ formatRate(aggregateRate(cited, turns)) }}</strong></span>
      </div>
      <TrendChart :rows="trend" unit="人" empty-label="所选时段没有活跃住户" />
      <details class="dash-detail" :open="tablesOpen">
        <summary>住户活跃与规则咨询明细</summary>
        <div class="dash-table-scroll" tabindex="0" role="region" aria-label="住户活跃与规则咨询明细">
          <table aria-label="住户活跃与规则咨询明细">
            <thead>
              <tr>
                <th scope="col">日期</th>
                <th scope="col">活跃住户</th>
                <th scope="col">规则咨询</th>
                <th scope="col">有据回答</th>
                <th scope="col">引用率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="day in events.daily" :key="day.day">
                <td>{{ day.day }}</td>
                <td>{{ formatCount(day.activeMembers) }}</td>
                <td>{{ formatCount(day.ruleAnswers) }}</td>
                <td>{{ formatCount(day.citedRuleAnswers) }}</td>
                <td :data-rate="day.citationRate === null ? 'empty' : 'value'">{{ formatRate(day.citationRate) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
      <div v-if="tablesOpen" class="event-counts">
        <h3>事件汇总</h3>
        <p v-if="!events.counts.length" class="dash-note">所选时段没有事件</p>
        <div v-else class="dash-table-scroll" tabindex="0" role="region" aria-label="事件汇总">
          <table aria-label="事件汇总">
            <thead>
              <tr>
                <th scope="col">事件名</th>
                <th scope="col">统计对象</th>
                <th scope="col">发生次数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in events.counts" :key="item.name">
                <td><code>{{ item.name }}</code></td>
                <td>{{ eventLabel(item.name) }}</td>
                <td>{{ formatCount(item.count) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>
