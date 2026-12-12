import { read } from './client'

export interface Post {
  postId: string
  title: string
  body: string
  category: 'idle' | 'meal' | 'sams'
  subtype?: string | null
  state: 'open' | 'closed' | 'hidden'
  pinned: boolean
  createdAt: string
  version: number
}

export interface PostDetail extends Post {
  authorLabel: string
  offer: {
    unitPriceFen: number
    remainingQty: number
    serviceDate: string
    slots: string[]
    cutoffAt: string
    pickupNote: string
  } | null
}

export interface BoardComment {
  commentId: string
  postId: string
  body: string
  authorLabel: string
  visibility: 'public' | 'anonymous' | 'legacy_private'
  hidden: boolean
  createdAt: string
  version: number
}

export const categoryLabels = { idle: '闲置转让', meal: '邻里餐食', sams: '邻里拼单' }
const subtypeLabels: Record<string, string> = {
  furniture: '家具家电', digital: '数码', kids: '母婴玩具', books: '图书',
  daily: '日用品', food: '食品生鲜', other: '其他',
}

export function postCategory(post: Post): string {
  const category = categoryLabels[post.category]
  if (post.category === 'meal') return category
  let subtype = post.subtype ? subtypeLabels[post.subtype] ?? post.subtype : '未分类'
  if (post.category === 'idle' && post.subtype === 'daily') subtype = '生活用品'
  return category + ' · ' + subtype
}

export const postStateLabels = { open: '进行中', closed: '已结束', hidden: '已下架' }

export function publicAuthor(comment: BoardComment): string {
  if (comment.visibility === 'anonymous') return '匿名住户'
  if (comment.visibility === 'legacy_private') return '住户'
  return comment.authorLabel
}

export interface Reason {
  code: string
  label: string
}

export async function enabledReasons(): Promise<Reason[]> {
  const reasons: Reason[] = []
  const seen = new Set<string>()
  let cursor: string | null = null
  do {
    const params = new URLSearchParams({ limit: '100' })
    if (cursor) params.set('cursor', cursor)
    const page: { items: (Reason & { enabled: boolean })[]; nextCursor: string | null } =
      await read('/api/v1/admin/form-options/reason?' + params)
    reasons.push(...page.items.filter(item => item.enabled))
    cursor = page.nextCursor
    if (cursor) {
      if (seen.has(cursor)) throw new Error('处置原因列表未能完整加载。')
      seen.add(cursor)
    }
  } while (cursor)
  return reasons
}
