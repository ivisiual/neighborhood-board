<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { StaleResponse } from '../api/client'
import { HttpError, write } from '../operations/client'

type Draft = { title: string, sections: { section: string, text: string }[] }
type Hit = { section: string, quote: string, score: number, lexical: number, vector?: number | null }
type Retrieval = { vectorEnabled: boolean, hits: Hit[] }

const props = defineProps<{ endpoint: string, draft: Draft | null }>()
const question = ref('')
const result = shallowRef<Retrieval | null>(null)
const problem = ref('')
const busy = ref(false)
let revision = 0

// Results only belong to the exact question and editor snapshot that produced them.
watch([question, () => props.draft], () => {
  revision++
  result.value = null
  problem.value = ''
  busy.value = false
})
onBeforeUnmount(() => { revision++ })

async function run() {
  const query = question.value.trim()
  if (busy.value || !query || !props.draft) return
  const ticket = ++revision
  busy.value = true
  problem.value = ''
  result.value = null
  try {
    const data = await write<Retrieval>(props.endpoint, { ...props.draft, query }, crypto.randomUUID())
    if (ticket === revision) result.value = data
  } catch (cause) {
    if (ticket !== revision || cause instanceof StaleResponse) return
    problem.value = cause instanceof HttpError ? cause.message : '暂时无法检索，请稍后重试。'
  } finally {
    if (ticket === revision) busy.value = false
  }
}
</script>

<template>
  <section class="draft-trial" aria-label="试问草稿" :aria-busy="busy">
    <div class="trial-controls">
      <input v-model="question" aria-label="试问问题" maxlength="300" autocomplete="off"
        placeholder="像住户一样提问，例如怎么取餐？" @keydown.enter.prevent="!$event.isComposing && run()">
      <button type="button" class="op-btn" :disabled="busy || !draft || !question.trim()" @click="run">
        {{ busy ? '检索中…' : '试问草稿' }}
      </button>
    </div>
    <p v-if="!draft">填完规则标题和各节内容后，即可试问。</p>
    <p v-else>只检索当前草稿，不会保存或发布。</p>
    <p v-if="problem" role="alert" class="op-error">{{ problem }}</p>
    <template v-if="result">
      <p role="status" class="trial-status">{{ result.vectorEnabled ? '混合检索' : '关键词检索' }} ·
        {{ result.hits.length ? '命中 ' + result.hits.length + ' 个切片' : '未找到相关切片，试试其他问法或补充规则。' }}</p>
      <div v-if="result.hits.length" class="trial-hits" tabindex="0" aria-label="草稿命中切片">
        <article v-for="(hit, i) in result.hits" :key="i">
          <b>{{ i + 1 }}. {{ hit.section }}</b>
          <p>{{ hit.quote }}</p>
          <div class="scores">
            <span>检索得分 {{ hit.score.toFixed(4) }}</span>
            <span>词项匹配 {{ hit.lexical.toFixed(4) }}</span>
            <span v-if="hit.vector != null">向量相似度 {{ hit.vector.toFixed(4) }}</span>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>

<style scoped>
.draft-trial { padding: 12px; margin-top: 12px; border: 1px solid var(--line); border-radius: 12px; background: #f6faf7; font-size: 14px; overflow-wrap: anywhere }
.trial-controls { display: flex; gap: 8px; flex-wrap: wrap }
.trial-controls input { flex: 1 1 190px; min-width: 0 }
.trial-controls button { min-width: 6.5em }
p { margin: 6px 0 0; line-height: 1.6 }
.draft-trial > p:not(.op-error, .trial-status) { color: var(--muted) }
.trial-status { font-weight: 600; color: var(--deep) }
.trial-hits { max-height: 16rem; overflow: auto }
article { border-top: 1px solid var(--line); padding-top: 10px; margin-top: 10px }
.scores { display: flex; gap: 4px 14px; flex-wrap: wrap; margin-top: 6px; color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums }
</style>
