export type AdminRole = 'viewer' | 'ops' | 'super'

export interface AdminMe {
  accountId: string
  communityId: string
  role: AdminRole
  permissions: string[]
}

export interface ApiErrorBody {
  code: string
  message: string
  traceId: string
}

export interface MetricDay {
  day: string
  submittedOrders: number
  submittedQty: number
}

export interface MetricSource {
  source: 'manual' | 'agent'
  submittedOrders: number
  share: number | null
}

export interface Metrics {
  from: string
  to: string
  timezone: 'Asia/Shanghai'
  asOf: string
  submittedOrders: number
  submittedQty: number
  createdDrafts: number
  convertedDrafts: number
  draftConversion: number | null
  pendingMembers: number
  daily: MetricDay[]
  sources: MetricSource[]
}

export interface EventDay {
  day: string
  activeMembers: number
  ruleAnswers: number
  citedRuleAnswers: number
  citationRate: number | null
}

export interface EventCount {
  name: string
  count: number
}

export interface EventMetrics {
  from: string
  to: string
  timezone: 'Asia/Shanghai'
  asOf: string
  daily: EventDay[]
  counts: EventCount[]
}
