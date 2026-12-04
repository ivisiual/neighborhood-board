<script setup lang="ts">
import { ref } from 'vue'
import DictionaryItems from '../components/config/DictionaryItems.vue'
const types = { reason: '内容处置原因', pickup: '公共取餐点' }
const kind = ref<keyof typeof types>('reason')
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar"><h1>数据字典</h1></header>
    <div class="range-pick dict-picker" role="group" aria-label="字典类型">
      <button v-for="(label, code) in types" :key="code" type="button" :aria-pressed="kind === code"
        @click="kind = code">{{ label }}</button>
    </div>
    <DictionaryItems :key="kind" :kind="kind" :label="types[kind]" />
  </section>
</template>

<style scoped>
.dict-picker { margin-bottom: 16px }
</style>
