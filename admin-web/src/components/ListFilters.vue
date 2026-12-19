<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { shiftDay } from '../metrics/range'
import Icon from './Icon.vue'

const props = defineProps<{
  applied: Record<string, string>
  fallback: string
  labels?: Record<string, Record<string, string>>
}>()
defineEmits<{ apply: [] }>()
const id = useId()
const expanded = ref(false)
const toggle = ref<HTMLButtonElement>()

const summary = computed(() => {
  const { from, to, ...rest } = props.applied
  const parts: string[] = []
  if (from && to) {
    const through = shiftDay(to, -1)
    parts.push(from === through ? from : from + ' 至 ' + through)
  }
  for (const [key, value] of Object.entries(rest)) {
    if (value.trim()) parts.push(props.labels?.[key]?.[value] ?? value.trim())
  }
  return parts.join(' · ') || props.fallback
})

// Invalid submissions leave the form open. A new query, including reset, closes it.
watch(() => props.applied, () => {
  if (expanded.value && toggle.value?.offsetWidth) toggle.value.focus({ preventScroll: true })
  expanded.value = false
})
</script>

<template>
  <button ref="toggle" type="button" class="filter-toggle" :aria-expanded="expanded" :aria-controls="id"
    @click="expanded = !expanded">
    <span>{{ summary }}</span>
    <strong><Icon name="sliders" />{{ expanded ? '收起' : '筛选' }}</strong>
  </button>
  <form :id="id" class="op-filters" @submit.prevent="$emit('apply')">
    <slot />
  </form>
</template>
