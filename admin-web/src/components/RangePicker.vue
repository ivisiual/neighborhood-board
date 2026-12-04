<script setup lang="ts">
import type { WindowDays } from '../metrics/range'

defineProps<{ days: WindowDays }>()
const emit = defineEmits<{ select: [days: WindowDays] }>()
</script>

<template>
  <div class="range-pick" role="group" aria-label="统计区间">
    <button type="button" data-range="7" :aria-pressed="days === 7" @click="emit('select', 7)">近 7 天</button>
    <button type="button" data-range="30" :aria-pressed="days === 30" @click="emit('select', 30)">近 30 天</button>
  </div>
</template>
