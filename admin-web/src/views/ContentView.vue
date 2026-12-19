<script setup lang="ts">
import ListFilters from '../components/ListFilters.vue'
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { StaleResponse } from '../api/client'
import { can } from '../session/session'
import { HttpError, read, useCursorList, write } from '../operations/client'
import {
  categoryLabels, enabledReasons, postCategory, postStateLabels, publicAuthor,
  type BoardComment, type Post, type PostDetail, type Reason,
} from '../operations/content'

type Tab = 'posts' | 'comments'
type Target =
  | { kind: 'post'; row: Post; action: 'detail' | 'pin' | 'hide' }
  | { kind: 'comment'; row: BoardComment; action: 'detail' | 'hide' }

const postsPath = '/api/v1/admin/posts'
const commentsPath = '/api/v1/admin/comments'
const tab = ref<Tab>(can('posts.read') ? 'posts' : 'comments')
const posts = reactive(useCursorList<Post>(postsPath))
const comments = reactive(useCursorList<BoardComment>(commentsPath))
const list = computed(() => tab.value === 'posts' ? posts : comments)
const postFilters = reactive({ q: '', category: '', state: '' })
const commentFilters = reactive({ q: '', postId: '', hidden: '' })
const notice = ref('')
const modal = ref<HTMLDialogElement>()
const target = ref<Target | null>(null)
const detail = ref<PostDetail | null>(null)
const reasons = ref<Reason[]>([])
const reasonCode = ref('')
const reasonNote = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const request = ref<{ key: string; body: object } | null>(null)
let dialogSequence = 0

const actionLabel = computed(() => {
  const t = target.value
  if (!t) return ''
  if (t.action === 'detail') return t.kind === 'post' ? '帖子详情' : '留言详情'
  if (t.action === 'pin') return t.row.pinned ? '取消置顶' : '置顶帖子'
  return t.kind === 'post' ? '下架帖子' : '隐藏留言'
})
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hour12: false,
})
const priceFormat = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' })
const slotLabels: Record<string, string> = { lunch: '午餐', dinner: '晚餐' }
function date(value: string) { return dateFormat.format(new Date(value)) }

function applyFilters() {
  notice.value = ''
  if (tab.value === 'posts' && can('posts.read')) return posts.search({ ...postFilters, q: postFilters.q.trim() })
  if (tab.value === 'comments' && can('comments.read')) return comments.search({
    ...commentFilters, q: commentFilters.q.trim(), postId: commentFilters.postId.trim(),
  })
}
function switchTab(next: Tab) {
  // Switching tabs on a phone restores the last query, not an unsubmitted draft.
  if (window.matchMedia('(max-width: 600px)').matches) {
    if (next === 'posts') Object.assign(postFilters, posts.applied)
    else Object.assign(commentFilters, comments.applied)
  }
  tab.value = next
  void applyFilters()
}
function showPostComments(row: Post) {
  Object.assign(commentFilters, { q: '', postId: row.postId, hidden: '' })
  tab.value = 'comments'
  void applyFilters()
}
function resetFilters() {
  if (tab.value === 'posts') Object.assign(postFilters, { q: '', category: '', state: '' })
  else Object.assign(commentFilters, { q: '', postId: '', hidden: '' })
  void applyFilters()
}

async function prepare(t: Target) {
  const sequence = ++dialogSequence
  error.value = ''
  loading.value = true
  try {
    if (t.action === 'detail' && can('posts.read')) {
      const result = await read<PostDetail>(postsPath + '/' + encodeURIComponent(t.row.postId))
      if (sequence === dialogSequence) detail.value = result
    } else if (t.action === 'hide') {
      if (!can('forms.read')) {
        error.value = '当前账号没有读取处置原因的权限。'
        return
      }
      const result = await enabledReasons()
      if (sequence === dialogSequence) reasons.value = result
    }
  } catch (e) {
    if (sequence !== dialogSequence || e instanceof StaleResponse) return
    error.value = e instanceof HttpError ? e.message : '无法读取，请重试。'
  } finally {
    if (sequence === dialogSequence) loading.value = false
  }
}
function open(t: Target) {
  target.value = t
  reasons.value = []
  reasonCode.value = ''
  reasonNote.value = ''
  detail.value = null
  request.value = null
  notice.value = ''
  if (!modal.value?.open) modal.value?.showModal()
  void prepare(t)
}
function close() {
  if (saving.value) return
  const needsRefresh = Boolean(request.value)
  ++dialogSequence
  modal.value?.close()
  target.value = null
  request.value = null
  if (needsRefresh) void list.value.reload()
}
async function confirm() {
  const t = target.value
  if (!t || t.action === 'detail' || saving.value || loading.value) return
  if (!can(t.kind === 'post' ? 'posts.moderate' : 'comments.moderate')) return
  if (!request.value) {
    if (t.action === 'hide' && !reasons.value.some(r => r.code === reasonCode.value)) return
    const body = t.action === 'pin'
      ? { pinned: !t.row.pinned, version: t.row.version }
      : { reasonCode: reasonCode.value, reasonNote: reasonNote.value.trim() || undefined, version: t.row.version }
    request.value = { key: crypto.randomUUID(), body }
  }
  const resource = t.kind === 'post' ? postsPath + '/' + t.row.postId : commentsPath + '/' + t.row.commentId
  const action = actionLabel.value
  const sequence = dialogSequence
  let finished = false
  saving.value = true
  error.value = ''
  try {
    await write(resource + '/' + t.action, request.value.body, request.value.key)
    if (sequence !== dialogSequence) return
    notice.value = action + '成功。'
    finished = true
  } catch (e) {
    if (sequence !== dialogSequence || e instanceof StaleResponse) return
    if (e instanceof HttpError && [403, 404, 409].includes(e.status)) {
      notice.value = e.status === 409 ? '记录已更新，请核对最新状态后重新操作。' : e.message
      finished = true
    } else if (e instanceof HttpError && e.status >= 400 && e.status < 500 && e.status !== 429 && e.status !== 408) {
      request.value = null
      if (t.action === 'hide' && e.status === 422) {
        reasonCode.value = ''
        reasons.value = []
        await prepare(t)
        if (target.value === t && !error.value) error.value = '处置原因或内容无效，请重新选择并核对。'
      } else error.value = e.message
    } else error.value = '操作结果尚未确认。可使用原请求重试，或关闭后刷新列表核对。'
  } finally {
    saving.value = false
  }
  if (finished) {
    request.value = null
    close()
    await list.value.reload()
  }
}
onMounted(() => { void applyFilters() })
onBeforeUnmount(() => { ++dialogSequence })
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar">
      <h1 id="content-title" tabindex="-1">帖子与留言</h1>
      <div class="range-pick" role="group" aria-label="内容类型">
        <button v-if="can('posts.read')" type="button" :aria-pressed="tab === 'posts'" @click="switchTab('posts')">帖子</button>
        <button v-if="can('comments.read')" type="button" :aria-pressed="tab === 'comments'" @click="switchTab('comments')">留言</button>
      </div>
    </header>
    <section class="dash-card op-panel">
      <ListFilters :applied="list.applied" :fallback="tab === 'posts' ? '全部帖子' : '全部留言'"
        :labels="{ category: categoryLabels, state: postStateLabels, hidden: { true: '已隐藏', false: '可见' } }" @apply="applyFilters">
        <template v-if="tab === 'posts'">
          <label>帖子标题<input v-model="postFilters.q" type="search" maxlength="120" placeholder="搜索标题"></label>
          <label>栏目<select v-model="postFilters.category"><option value="">全部栏目</option><option v-for="(label,key) in categoryLabels" :key="key" :value="key">{{ label }}</option></select></label>
          <label>帖子状态<select v-model="postFilters.state"><option value="">全部状态</option><option v-for="(label,key) in postStateLabels" :key="key" :value="key">{{ label }}</option></select></label>
        </template>
        <template v-else>
          <label>留言正文<input v-model="commentFilters.q" type="search" maxlength="120" placeholder="搜索留言"></label>
          <label>原帖编号<input v-model="commentFilters.postId" type="text" maxlength="36" placeholder="输入原帖编号"></label>
          <label>可见状态<select v-model="commentFilters.hidden"><option value="">全部状态</option><option value="false">可见</option><option value="true">已隐藏</option></select></label>
        </template>
        <div class="op-actions">
          <button type="submit" class="op-btn op-primary">查询</button>
          <button type="button" class="op-btn" @click="resetFilters">重置</button>
        </div>
      </ListFilters>
      <p v-if="notice" class="op-note" role="status">{{ notice }}</p>
      <p v-if="list.loading" class="op-note" role="status">正在读取{{ tab === 'posts' ? '帖子' : '留言' }}…</p>
      <div v-else-if="list.forbidden || list.error" class="op-error" role="alert">
        {{ list.forbidden ? '缺少查看此列表的权限。' : list.error }}
        <button v-if="!list.forbidden" type="button" class="op-btn" @click="list.reload()">重试</button>
      </div>
      <p v-else-if="!list.rows.length" class="op-note" role="status">没有符合条件的{{ tab === 'posts' ? '帖子' : '留言' }}。</p>
      <div v-else class="op-table-wrap config-list" role="region" aria-label="内容列表" tabindex="0">
        <table v-if="tab === 'posts'" class="op-table content-table">
          <thead><tr><th>帖子标题</th><th>栏目</th><th>状态</th><th>发布时间</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="p in posts.rows" :key="p.postId" :data-row-id="p.postId">
              <td class="content-subject">{{ p.title }} <span v-if="p.pinned" class="op-badge">已置顶</span></td>
              <td data-label="栏目">{{ postCategory(p) }}</td>
              <td data-label="状态" :data-state="p.state">{{ postStateLabels[p.state] }}</td>
              <td data-label="发布时间">{{ date(p.createdAt) }}</td>
              <td><div class="op-actions">
                <button type="button" class="op-btn" @click="open({kind:'post',row:p,action:'detail'})">查看详情</button>
                <button v-if="can('comments.read')" type="button" class="op-btn" @click="showPostComments(p)">查看留言</button>
                <template v-if="p.state !== 'hidden' && can('posts.moderate')">
                  <button v-if="p.state === 'open' || p.pinned" type="button" class="op-btn" @click="open({kind:'post',row:p,action:'pin'})">{{ p.pinned ? '取消置顶' : '置顶' }}</button>
                  <button type="button" class="op-btn op-danger" @click="open({kind:'post',row:p,action:'hide'})">下架</button>
                </template>
              </div></td>
            </tr>
          </tbody>
        </table>
        <table v-else class="op-table content-table">
          <thead><tr><th>留言正文</th><th>公开署名</th><th>可见状态</th><th>发布时间</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="c in comments.rows" :key="c.commentId" :data-row-id="c.commentId">
              <td><span class="comment-excerpt">{{ c.body }}</span></td>
              <td data-label="公开署名">{{ publicAuthor(c) }}</td>
              <td data-label="可见状态" :data-state="c.hidden ? 'hidden' : 'open'">{{ c.hidden ? '已隐藏' : '可见' }}</td>
              <td data-label="发布时间">{{ date(c.createdAt) }}</td>
              <td><div class="op-actions">
                <button type="button" class="op-btn" @click="open({kind:'comment',row:c,action:'detail'})">查看详情</button>
                <button v-if="!c.hidden && can('comments.moderate')" type="button" class="op-btn op-danger" @click="open({kind:'comment',row:c,action:'hide'})">隐藏</button>
              </div></td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="!list.forbidden" class="op-pager" aria-label="内容列表分页">
        <button type="button" class="op-btn" :disabled="list.page <= 1 || list.loading" @click="list.prev()">上一页</button>
        <span>第 {{ list.page }} 页</span>
        <button type="button" class="op-btn" :disabled="!list.hasNext || list.loading" @click="list.next()">下一页</button>
      </nav>
    </section>
    <dialog ref="modal" class="content-dialog" aria-labelledby="content-dialog-title" @cancel.prevent="close">
      <template v-if="target">
        <div class="dash-head"><h2 id="content-dialog-title">{{ actionLabel }}</h2><button type="button" class="op-btn" :disabled="saving" @click="close">关闭</button></div>
        <p class="content-lead">{{ target.kind === 'post' ? target.row.title : publicAuthor(target.row) }}</p>
        <p v-if="target.kind === 'comment'" class="content-text">{{ target.row.body }}</p>
        <p v-if="target.action === 'hide'" class="op-note">{{ target.kind === 'post' ? '下架后，帖子将退出大厅并停止接受新预订。已有订单仍可履约。' : '隐藏后，住户将无法在原帖看到这条留言。' }}</p>
        <p v-if="target.action === 'pin'" class="op-note">{{ target.row.pinned ? '取消后，帖子将恢复普通排序。' : '帖子将在所属栏目置顶展示。' }}</p>
        <p v-if="loading" class="op-note" role="status">正在读取…</p>
        <div v-if="error" class="op-error" role="alert">{{ error }}
          <button v-if="!request && !loading && (target.action === 'detail' || (target.action === 'hide' && !reasons.length))" type="button" class="op-btn" @click="prepare(target)">重试加载</button>
        </div>
        <template v-if="target.action === 'detail'">
          <p v-if="target.kind === 'comment'" class="op-note">原帖编号 {{ target.row.postId }}</p>
          <template v-if="detail">
            <h3 v-if="target.kind === 'comment'">原帖 · {{ detail.title }}</h3>
            <p class="op-note">{{ postCategory(detail) }} · {{ postStateLabels[detail.state] }} · {{ detail.authorLabel }} · {{ date(detail.createdAt) }}</p>
            <p class="content-text">{{ detail.body }}</p>
            <section v-if="detail.category === 'meal'" aria-label="预订报价">
              <h3>预订报价</h3>
              <dl v-if="detail.offer" class="offer-fields">
                <dt>供应日期</dt><dd>{{ detail.offer.serviceDate }}</dd>
                <dt>餐次</dt><dd>{{ detail.offer.slots.map(slot => slotLabels[slot] ?? slot).join('、') }}</dd>
                <dt>每份单价</dt><dd>{{ priceFormat.format(detail.offer.unitPriceFen / 100) }}</dd>
                <dt>剩余份数</dt><dd>{{ detail.offer.remainingQty }} 份</dd>
                <dt>截单时间</dt><dd>{{ date(detail.offer.cutoffAt) }}（北京时间）</dd>
                <dt>取餐说明</dt><dd>{{ detail.offer.pickupNote || '未填写' }}</dd>
              </dl>
              <p v-else class="op-note">此帖没有预订报价。</p>
            </section>
            <p v-if="target.kind === 'post'" class="op-note">帖子编号 {{ detail.postId }}</p>
          </template>
        </template>
        <form v-else @submit.prevent="confirm">
          <div v-if="target.action === 'hide' && !loading" class="content-fields">
            <label>处置原因<select v-model="reasonCode" name="reasonCode" required :disabled="saving || !!request || !reasons.length">
              <option value="">请选择原因</option><option v-for="r in reasons" :key="r.code" :value="r.code">{{ r.label }}</option>
            </select></label>
            <p v-if="!error && !reasons.length" class="op-note">当前没有启用的原因，请联系超级管理员维护处置字典。</p>
            <label>补充说明（选填）<textarea v-model="reasonNote" name="reasonNote" maxlength="240" rows="2" :disabled="saving || !!request"></textarea></label>
          </div>
          <div class="op-actions content-confirm">
            <button type="button" class="op-btn" :disabled="saving" @click="close">取消</button>
            <button type="submit" class="op-btn" :class="target.action === 'hide' ? 'op-danger' : 'op-primary'" data-testid="confirm-action"
              :disabled="saving || loading || (target.action === 'hide' && !reasonCode)">{{ saving ? '提交中…' : request ? '重试原请求' : '确认' + actionLabel }}</button>
          </div>
        </form>
      </template>
    </dialog>
  </section>
</template>

<style scoped>
.offer-fields { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 6px 16px; }
.offer-fields dt { color: var(--dash-muted); }
.offer-fields dd { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.content-subject { max-width: 24rem; min-width: 9rem; white-space: normal; overflow-wrap: anywhere; }
.comment-excerpt { display: -webkit-box; max-width: 24rem; min-width: 10rem; white-space: normal; overflow: hidden; overflow-wrap: anywhere; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.content-dialog { width: min(32rem, calc(100vw - 2rem)); max-height: 85vh; padding: clamp(18px, 4vw, 28px); border: 1px solid var(--dash-line); border-radius: 14px; color: var(--dash-ink); background: white; box-shadow: 0 16px 64px #1c3c3029; }
.content-dialog::backdrop { background: #163b3090; }
.content-dialog h2, .content-dialog h3 { margin: 0; }
.content-dialog h2 { font-size: 20px; }
.content-dialog h3 { margin-top: 1rem; font-size: 15px; }
.content-lead { font-weight: 650; overflow-wrap: anywhere; }
.content-text { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.65; }
.content-fields, .content-fields label { display: grid; gap: 6px; }
.content-fields { gap: 12px; }
.content-fields label { font-size: 13px; font-weight: 600; }
.content-fields select, .content-fields textarea { border: 1px solid var(--dash-line); border-radius: 6px; padding: 8px; font: inherit; width: 100%; background: white; color: inherit; }
.content-confirm { justify-content: flex-end; margin-top: 18px; }
</style>
