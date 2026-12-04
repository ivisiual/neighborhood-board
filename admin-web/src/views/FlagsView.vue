<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import ConfigEditor from '../components/config/ConfigEditor.vue'
import { useCursorList } from '../operations/client'
import { can } from '../session/session'

const base = '/api/v1/admin/feature-flags'
const labels = { booking: '餐食预订', comments: '邻里留言', assistant: '智能客服' }
interface Flag { code: keyof typeof labels; enabled: boolean; impact: string; version: number }
const list = useCursorList<Flag>(base)
const { rows, loading, error, forbidden, reload } = list
const selected = ref<Flag | null>(null)
const reason = ref('')
const note = ref('')
const entryLabels = { booking: '创建和确认预订', assistant: '向客服提问', comments: '发表留言' }
const entries = computed(() => rows.value.map(flag => ({ label: entryLabels[flag.code], enabled: flag.enabled })))
onMounted(reload)

function edit(flag: Flag) {
  selected.value = flag
  reason.value = ''
  note.value = ''
}
function command() {
  const flag = selected.value
  if (!can('flags.write') || !flag || !reason.value.trim()) return null
  return { path: base + '/' + flag.code, method: 'PATCH' as const,
    body: { version: flag.version, enabled: !flag.enabled, reason: reason.value.trim() } }
}
function close(refresh: boolean) {
  selected.value = null
  if (refresh) void reload()
}
function done(message: string) {
  note.value = message
  close(true)
}
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar"><h1>功能开关</h1></header>
    <section class="op-panel">
      <p v-if="note" class="op-note" role="status">{{ note }}</p>
      <p v-if="loading" class="op-note" role="status">正在读取功能开关…</p>
      <p v-else-if="error" class="op-error" role="alert">{{ forbidden ? '缺少查看功能开关的权限。' : error }}
        <button v-if="!forbidden" type="button" class="op-btn" @click="reload">重试</button></p>
      <p v-else-if="!rows.length" class="op-note">当前小区没有功能开关。</p>
      <ul v-else class="flags-list">
        <li v-for="flag in rows" :key="flag.code" :data-flag="flag.code">
          <div class="flag-copy"><h2>{{ labels[flag.code] || flag.code }}</h2><p>{{ flag.impact }}</p></div>
          <div class="op-actions"><span class="op-badge" :class="{ off: !flag.enabled }">{{ flag.enabled ? '已启用' : '已停用' }}</span>
            <button v-if="can('flags.write')" type="button" class="op-btn" @click="edit(flag)">{{ flag.enabled ? '停用' : '启用' }}</button></div>
        </li>
      </ul>
      <details v-if="rows.length && !loading && !error" class="entry-preview">
        <summary>住户入口预览</summary>
        <dl><template v-for="entry in entries" :key="entry.label"><dt>{{ entry.label }}</dt><dd>{{ entry.enabled ? '可使用' : '已暂停' }}</dd></template>
          <dt>查询与交接已有订单</dt><dd>可使用</dd></dl>
      </details>
    </section>
    <ConfigEditor v-if="selected" :title="(selected.enabled ? '停用' : '启用') + labels[selected.code]"
      :confirm-label="selected.enabled ? '确认停用' : '确认启用'" :danger="selected.enabled" :command="command" @close="close" @done="done">
      <p>{{ selected.impact }}</p>
      <label>变更原因<textarea v-model="reason" name="reason" maxlength="240" rows="3" required autofocus /></label>
    </ConfigEditor>
  </section>
</template>

<style scoped>
.flags-list { list-style: none; padding: 0; margin: 0 }
.flags-list li { display: flex; flex-wrap: wrap; gap: 12px 24px; align-items: center; justify-content: space-between; padding: 18px 0; border-bottom: 1px solid var(--line) }
.flags-list li:last-child { border: 0 }
.flag-copy h2 { margin: 0; font-size: 16px }
.flag-copy p { color: var(--muted); margin: 3px 0 0 }
.entry-preview { padding-top: 14px; border-top: 1px solid var(--line) }
.entry-preview summary { color: var(--deep); font-weight: 600; cursor: pointer }
.entry-preview dl { display: grid; grid-template-columns: max-content auto; gap: 4px 20px }
.entry-preview dd { margin: 0 }
.off { background: #f0f0eb; color: #62675e }
</style>
