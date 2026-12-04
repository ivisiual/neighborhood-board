<script setup lang="ts">
import { state } from './session/session'
</script>

<template>
  <p v-if="state.status === 'unknown'" class="boot" role="status">正在读取会话</p>
  <RouterView v-else />
</template>
