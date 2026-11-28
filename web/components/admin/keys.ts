import type { AuditQuery, AdminUserQuery } from '@/lib/types';

/** 后台所有 TanStack Query 的 key 都从这里出，保证“改完哪些要作废”只有一处事实。 */
export const adminKeys = {
  all: ['admin'] as const,
  overview: ['admin', 'overview'] as const,
  users: (filters: Omit<AdminUserQuery, 'before' | 'limit'>) => ['admin', 'users', filters] as const,
  usersRoot: ['admin', 'users'] as const,
  user: (id: string) => ['admin', 'user', id] as const,
  invites: ['admin', 'invites'] as const,
  quotaRequests: (status: 'pending' | 'resolved' | 'all') => ['admin', 'quota-requests', status] as const,
  quotaRequestsRoot: ['admin', 'quota-requests'] as const,
  audit: (filters: Omit<AuditQuery, 'before' | 'limit'>) => ['admin', 'audit', filters] as const,
  settings: ['admin', 'settings'] as const,
  featured: ['admin', 'featured'] as const,
  budget: ['admin', 'budget'] as const,
  workflows: ['admin', 'workflows'] as const,
  workflowDefault: ['admin', 'workflows', 'default-summary'] as const,
  workflowRouting: ['admin', 'workflows', 'routing'] as const,
  workflowStarters: ['admin', 'workflows', 'starters'] as const,
  /** 研究流程健康度（§11.3.4 页面守卫用；与列表/详情各自一条 key）。 */
  workflowHealth: ['admin', 'workflows', 'health'] as const,
  /** §28 计费域：五个页签各用一条 key，改完只需作废自己那一条。 */
  billingOverview: ['admin', 'billing', 'overview'] as const,
  billingPlans: ['admin', 'billing', 'plans'] as const,
  billingSubscriptions: (filters: Record<string, string | null | undefined>) =>
    ['admin', 'billing', 'subscriptions', filters] as const,
  billingOrders: (filters: Record<string, string | null | undefined>) =>
    ['admin', 'billing', 'orders', filters] as const,
  billingSettings: ['admin', 'billing', 'settings'] as const,
};
