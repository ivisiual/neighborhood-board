<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { StaleResponse } from '../../api/client'
import { HttpError, write } from '../../operations/client'

interface Command {
  path: string
  method: 'POST' | 'PATCH'
  body: object
}

const props = defineProps<{
  title: string
  confirmLabel: string
  command: () => Command | null
  danger?: boolean
}>()
const emit = defineEmits<{ close: [refresh: boolean]; done: [notice: string, saved: boolean] }>()
const dialog = ref<HTMLDialogElement>()
const busy = ref(false)
const uncertain = ref(false)
const error = ref('')
let pending: (Command & { key: string }) | null = null
let mounted = true

onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => { mounted = false })

function close() {
  if (busy.value) return
  dialog.value?.close()
  emit('close', uncertain.value)
}

function done(message: string, saved = false) {
  dialog.value?.close()
  emit('done', message, saved)
}

async function submit() {
  if (busy.value) return
  if (!pending) {
    const command = props.command()
    if (!command) {
      error.value = '请填写完整并核对输入内容。'
      return
    }
    pending = { ...command, key: crypto.randomUUID() }
  }
  busy.value = true
  error.value = ''
  try {
    await write(pending.path, pending.body, pending.key, pending.method)
    if (mounted) done(props.title + '成功。', true)
  } catch (cause) {
    if (!mounted || cause instanceof StaleResponse) return
    if (cause instanceof HttpError && [403, 404, 409].includes(cause.status)) {
      done(cause.status === 409 ? '记录已经变化，请核对最新状态后再操作。' : cause.message)
    } else if (cause instanceof HttpError && cause.status < 500 && ![408, 429].includes(cause.status)) {
      pending = null
      uncertain.value = false
      error.value = cause.message
    } else {
      uncertain.value = true
      error.value = '提交结果尚未确认。可重试原请求，或关闭后查看最新状态。'
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <dialog ref="dialog" class="config-dialog" aria-labelledby="config-dialog-heading" @cancel.prevent="close">
    <form @submit.prevent="submit">
      <h2 id="config-dialog-heading">{{ title }}</h2>
      <fieldset :disabled="busy || uncertain"><slot /></fieldset>
      <p v-if="error" class="op-error" role="alert">{{ error }}</p>
      <div class="op-actions">
        <button type="button" class="op-btn" :disabled="busy" @click="close">取消</button>
        <button type="submit" class="op-btn" :disabled="busy" :class="danger ? 'op-danger' : 'op-primary'">
          {{ busy ? '提交中…' : uncertain ? '重试原请求' : confirmLabel }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.config-dialog { width: min(470px, calc(100vw - 28px)); max-height: 85dvh; padding: 24px; border: 1px solid var(--line); border-radius: 14px; color: var(--fg); }
.config-dialog::backdrop { background: #173a3075 }
.config-dialog h2 { margin: 0 0 15px; font-size: 20px }
fieldset { min-width: 0; display: grid; gap: 14px; padding: 0; margin: 0 0 18px; border: 0 }
fieldset :deep(p) { margin: 0; overflow-wrap: anywhere }
fieldset :deep(label) { display: grid; gap: 4px; font-weight: 600 }
fieldset :deep(textarea) { resize: vertical }
.op-actions { justify-content: flex-end }
</style>
