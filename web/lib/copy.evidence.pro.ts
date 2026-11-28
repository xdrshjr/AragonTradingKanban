/**
 * ★机构级（spec §15）新增前端文案：12 章分组、结论卡、矩阵与权益曲线。
 *
 * **为什么不并进 `copy.evidence.ts`**：那个文件被 `components/workflow/*` 直接引用
 * （`ReviewFindings` / `StepFields`），并进它会让工作流编辑器路由的 chunk 一起变大。
 * 实测：并入后编辑器路由从 229.9 → 230.4 kB，直接越过 `check-bundle.mjs` 锁定在
 * 230 kB 的编辑器预算。文案只有报告侧用，就该只出现在报告侧的 chunk 里。
 */

export const copyEvidencePro = {
  groups: {
    conclusion: '结论',
    facts: '事实',
    evidence: '证据',
    inference: '推断',
    disclosure: '合规',
  } as Record<string, string>,
  outline: {
    collapse: '折叠该组',
    expand: '展开该组',
    shortcutHint: '⌘/Ctrl + [ ] 组内切章，加 Shift 跨组',
  },
  matrix: {
    empty: '矩阵没有可用数据',
    narrowHint: '窄栏已改为逐行显示',
  },
  equity: {
    title: '资金曲线与回撤',
    equityAxis: '权益（归一化）',
    drawdownAxis: '回撤',
    empty: '资金曲线没有可用数据',
  },
  exec: {
    title: '结论摘要',
    rating: '评级',
    target: '目标价',
    upside: '上行空间',
    reasons: '理由',
    risks: '风险',
    asOf: '数据时点',
    depth: (level: number) => `深度 L${level}`,
  },
  confidence: {
    label: '置信度',
    low: '低',
    medium: '中',
    high: '高',
    basis: '依据',
  },
  status: {
    present: '有内容',
    degraded: '降级',
    missing: '缺失',
    coverage: (present: number, expected: number) => `覆盖 ${present}/${expected} 章`,
  },
  depth: {
    label: (level: number) => `深度 L${level}`,
    legacy: '未含机构级章节',
  },
} as const;
