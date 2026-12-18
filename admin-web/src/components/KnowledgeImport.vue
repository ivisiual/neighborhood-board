<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
type Section = { section: string; text: string }
type ImportPreview = { title: string; sections: Section[]; chunks: Section[]; duplicateTitle: string | null; vectorEnabled: boolean }
const props = defineProps<{ loadPreview: (file: File) => Promise<ImportPreview>; hasDraft: boolean }>()
const emit = defineEmits<{ apply: [payload: { title: string; sections: Section[] }] }>()
const MAX = 4 * 1024 * 1024
const PAGE = 5
const ACCEPT = '.txt,.md,.markdown,.docx,.pdf,text/plain,text/markdown,text/x-markdown,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document'
const EXT = /\.(txt|md|markdown|docx|pdf)$/i
const inputRef = ref<HTMLInputElement | null>(null)
const confirmRef = ref<HTMLButtonElement | null>(null)
const loading = ref(false)
const error = ref('')
const name = ref('')
const preview = shallowRef<ImportPreview | null>(null)
const keyword = ref('')
const page = ref(0)
const ask = ref(false)
let seq = 0
let alive = true
onBeforeUnmount(() => { alive = false; seq++ })
function wipeResult() {
  preview.value = null
  keyword.value = ''
  page.value = 0
  ask.value = false
}
function clearAll() {
  seq++
  loading.value = false
  error.value = ''
  name.value = ''
  wipeResult()
  if (inputRef.value) inputRef.value.value = ''
}
async function onPick(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const ticket = ++seq
  error.value = ''
  wipeResult()
  name.value = file.name
  const badExt = !EXT.test(file.name)
  if (badExt || file.size <= 0 || file.size > MAX) {
    loading.value = false
    wipeResult()
    error.value = badExt ? '仅支持 TXT、Markdown、DOCX、PDF' : file.size <= 0 ? '文件不能为空' : '文件不能超过 4MB'
    return
  }
  loading.value = true
  try {
    const data = await props.loadPreview(file)
    if (!alive || ticket !== seq) return
    preview.value = data
    keyword.value = ''
    page.value = 0
  } catch (err: unknown) {
    if (!alive || ticket !== seq) return
    wipeResult()
    error.value = err instanceof Error && err.message ? err.message : '解析失败'
  } finally {
    if (alive && ticket === seq) loading.value = false
  }
}
const filtered = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  const list = preview.value?.chunks ?? []
  return q ? list.filter((c) => `${c.section}\n${c.text}`.toLowerCase().includes(q)) : list
})
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / PAGE)))
const safePage = computed(() => Math.min(page.value, pages.value - 1))
const visible = computed(() => filtered.value.slice(safePage.value * PAGE, safePage.value * PAGE + PAGE))
const canApply = computed(() => !!preview.value && preview.value.duplicateTitle == null && !loading.value)
function onSearch(e: Event) {
  keyword.value = (e.target as HTMLInputElement).value
  page.value = 0
}
function move(step: number) {
  page.value = Math.max(0, Math.min(safePage.value + step, pages.value - 1))
}
function requestApply() {
  if (!canApply.value) return
  if (!props.hasDraft) { commit(); return }
  ask.value = true
  void nextTick(() => confirmRef.value?.focus())
}
function commit() {
  const cur = preview.value
  if (!cur || cur.duplicateTitle != null || loading.value) return
  emit('apply', { title: cur.title, sections: cur.sections.map((s) => ({ section: s.section, text: s.text })) })
  clearAll()
}
</script>

<template>
  <section class="knowledge-import" :aria-busy="loading" aria-label="从文件导入">
    <div class="line">
      <label class="op-btn picker">选择文件<input type="file" aria-label="选择文件"
        ref="inputRef" :accept="ACCEPT" @change="onPick"></label>
      <span class="op-note">TXT、Markdown、DOCX、文字版 PDF · 最大 4 MB</span>
    </div>
    <div v-if="name" class="line">
      <strong>{{ name }}</strong>
      <button type="button" class="op-btn" @click="clearAll">清除</button>
    </div>
    <span v-if="loading" role="status">正在提取章节和切片…</span>
    <span v-if="error" role="alert" class="op-error">{{ error }}</span>
    <template v-if="preview">
      <div role="status">{{ preview.sections.length }} 节 · {{ preview.chunks.length }} 个切片 · 发布后{{ preview.vectorEnabled ? '自动向量化' : '使用关键词检索' }}</div>
      <p v-if="preview.duplicateTitle" class="op-error" role="alert">内容与《{{ preview.duplicateTitle }}》重复，请查看已有规则。</p>
      <details>
        <summary>预览切片 · {{ preview.title }}</summary>
        <input :value="keyword" @input="onSearch" type="search" aria-label="查找切片" placeholder="搜索章节或正文" @keydown.enter.prevent>
        <p v-if="!filtered.length" role="status">没有匹配的切片，试试其他关键词。</p>
        <div v-else class="results">
          <article v-for="(chunk, i) in visible" :key="i">
            <b>{{ chunk.section }}</b><p>{{ chunk.text }}</p>
          </article>
        </div>
        <div v-if="filtered.length > PAGE" class="line">
          <button type="button" class="op-btn" :disabled="safePage <= 0" @click="move(-1)">上一批</button>
          <span>{{ safePage + 1 }}/{{ pages }}</span>
          <button type="button" class="op-btn" :disabled="safePage + 1 >= pages" @click="move(1)">下一批</button>
        </div>
      </details>
      <div v-if="ask" class="line">
        <span role="alert">当前标题和章节会被覆盖。</span>
        <button type="button" class="op-btn" ref="confirmRef" @click="ask = false">保留原内容</button>
        <button type="button" class="op-btn" @click="commit">确认覆盖</button>
      </div>
      <button v-else type="button" class="op-btn" :disabled="!canApply" @click="requestApply">填入草稿</button>
    </template>
  </section>
</template>

<style scoped>
.knowledge-import { display:grid; gap:10px; padding:14px; border:1px dashed #9cb5a6; border-radius:12px; background:#f6faf7; overflow-wrap:anywhere; font-size:14px }
.line { display:flex; align-items:center; gap:10px; flex-wrap:wrap }
.knowledge-import .picker { display:inline-flex; position:relative; overflow:hidden; color:#fff; background:#285a44 }
.picker:focus-within { outline:2px solid #24593f; outline-offset:3px }
.knowledge-import .picker input { position:absolute; inset:0; width:100%; height:100%; opacity:0; cursor:pointer }
summary { cursor:pointer; color:#24593f; font-weight:600; padding-block:6px }
.results { max-height:16rem; overflow:auto; padding:6px }
article { padding-block:8px; border-bottom:1px solid var(--line) }
p { margin:4px 0; line-height:1.65 }
.knowledge-import > button { justify-self:start }
</style>
