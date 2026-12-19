<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import DictionaryItems from '../components/config/DictionaryItems.vue'

const types = {
  reason: { label: '内容处置原因', usage: '运营员下架帖子、隐藏留言时可选择的原因。' },
  pickup: { label: '公共取餐点', usage: '已审核住户可查看，供餐住户发布餐食时可选择。' },
}
const route = useRoute()
const router = useRouter()
const kind = computed(() => route.query.type === 'pickup' ? 'pickup' : 'reason')
function select(code: keyof typeof types) {
  void router.replace({ name: 'dictionaries', query: { type: code } })
}
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar"><h1>数据字典</h1></header>
    <div class="dict-picker" role="group" aria-label="字典类型">
      <button v-for="(type, code) in types" :key="code" type="button" :data-kind="code"
        :aria-label="type.label" :aria-pressed="kind === code" @click="select(code)">
        <strong>{{ type.label }}</strong>
        <span>{{ type.usage }}</span>
      </button>
    </div>
    <DictionaryItems :key="kind" :kind="kind" :label="types[kind].label" />
  </section>
</template>

<style scoped>
.dict-picker { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 230px), 1fr)); gap: 12px; margin-bottom: 18px }
.dict-picker button { display: grid; gap: 4px; padding: 14px 18px; border: 1px solid var(--line); border-radius: 10px; background: white; color: var(--fg); text-align: left; cursor: pointer }
.dict-picker button[aria-pressed="true"] { border-color: #35704d; background: #edf5ea; box-shadow: inset 3px 0 #35704d }
.dict-picker span { color: var(--muted); font-size: 14px; font-weight: 400 }
@media (max-width: 600px) {
  .dict-picker { grid-template-columns: 1fr 1fr; gap: 4px; padding: 4px; background: #e5ece4; margin-bottom: 14px; border-radius: 12px }
  .dict-picker button { border: 0; padding: 6px; min-height: 40px; background: none; text-align: center; align-items: center; color: var(--muted) }
  .dict-picker button[aria-pressed="true"] { color: var(--pine); background: white; box-shadow: 0 1px 4px #1c3f291c }
  .dict-picker span { display: none }
}
</style>
