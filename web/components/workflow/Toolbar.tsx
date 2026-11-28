'use client';

import {
  Hand,
  LayoutGrid,
  Maximize2,
  MousePointer2,
  Plus,
  Redo2,
  Search,
  ShieldCheck,
  StickyNote,
  Undo2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useEffect, useState } from 'react';

import { cn } from '@/lib/cn';
import { copyWorkflow } from '@/lib/workflow/copy.workflow';
import { canvasCopy } from '@/lib/workflow/copy.canvas';

import { notify } from '../ui/Toast';

export const DRAG_KIND_MIME = 'application/x-aragon-wf-kind';
export type AddableKind = 'step' | 'gate' | 'note';
export type CanvasMode = 'select' | 'pan';

export interface ToolbarProps {
  readOnly: boolean;
  mode: CanvasMode;
  canUndo: boolean;
  canRedo: boolean;
  onMode: (mode: CanvasMode) => void;
  onAdd: (kind: AddableKind) => void;
  onUndo: () => void;
  onRedo: () => void;
  onLayout: () => void;
  onFit: () => void;
  onZoom: (direction: 1 | -1) => void;
  onSearch: () => void;
}

interface ToolButtonProps {
  label: string;
  hint?: string;
  pressed?: boolean;
  disabled?: boolean;
  /** 不可用的原因：既进 `title`，也作为点击时的 toast（VG4）。 */
  disabledReason?: string;
  onClick: () => void;
  children: React.ReactNode;
  testId?: string;
}

/** 可见 tooltip 层的类名（hover 与 focus 双通道，纯 CSS 零依赖 —— R-V5 的削减手段）。 */
const TOOLTIP_CLASS = cn(
  'pointer-events-none absolute left-1/2 top-full z-40 hidden -translate-x-1/2 translate-y-1',
  'whitespace-nowrap rounded-[var(--radius-sm)] border border-[var(--border-strong)]',
  'bg-[var(--bg-surface-3)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]',
  'shadow-[var(--shadow-pop)] group-hover:block group-focus-within:block',
);

/**
 * 工具条图标按钮（迭代 3 / VG4 + VG5）。
 *
 * 原实现只有 `title` 与 `aria-label`：**没有可见 tooltip**，而原生 `title` 要悬停一秒才出现，
 * 键盘用户根本看不到（AC-V13 要求 hover 与 focus 两个通道都触发）。
 *
 * 这里用 **CSS 的 `group-hover` / `group-focus-within`** 而不是 Radix Tooltip：后者会把
 * `@radix-ui/react-tooltip` + `@floating-ui` 拖进编辑器路由（实测 222.2 → 233.6 kB，超 230 预算）。
 * 规范的意图是"看得见"，不是"用某个库"；同时保留原生 `title` 作为读屏与无 hover 环境的兜底。
 *
 * 禁用时用 `aria-disabled`（**仍可聚焦**）+ 点击 toast 解释原因，而不是原生 `disabled`
 * （原生 disabled 让按钮退出 Tab 顺序、读屏跳过，正是"点了像没点"的根源）。
 */
function ToolButton({ label, hint, pressed, disabled, disabledReason, onClick, children, testId }: ToolButtonProps) {
  const title = hint ? `${label}（${hint}）` : label;
  const blocked = Boolean(disabled);
  const explanation = blocked ? (disabledReason ?? title) : title;
  return (
    <span className="group relative inline-flex">
      <button
        type="button"
        title={explanation}
        aria-label={title}
        aria-pressed={pressed}
        aria-disabled={blocked || undefined}
        data-testid={testId}
        onClick={(event) => {
          if (blocked) {
            event.preventDefault();
            // 可见反馈而不是"点了像没点"；没有具体原因时也不静默。
            notify.info(explanation);
            return;
          }
          onClick();
        }}
        className={cn(
          'inline-flex h-6 min-w-6 items-center justify-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-[12px] text-[var(--text-secondary)]',
          'transition-colors duration-[var(--dur-fast)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]',
          pressed && 'bg-[var(--bg-active)] text-[var(--text-primary)]',
          blocked && 'cursor-not-allowed opacity-40',
        )}
      >
        {children}
        <span role="tooltip" aria-hidden="true" className={TOOLTIP_CLASS}>
          {explanation}
        </span>
      </button>
    </span>
  );
}

/** 触摸设备没有悬停，拖拽提示只会误导；用 `matchMedia('(hover: none)')` 判断（§11.3.6）。 */
function TouchHint() {
  const [touch, setTouch] = useState(false);
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const query = window.matchMedia('(hover: none)');
    setTouch(query.matches);
    const listener = (event: MediaQueryListEvent) => setTouch(event.matches);
    query.addEventListener('change', listener);
    return () => query.removeEventListener('change', listener);
  }, []);
  return (
    <span className="ml-2 shrink-0 text-[10.5px] text-[var(--text-tertiary)]" data-testid="wf-touch-hint">
      {touch ? canvasCopy.guide.tapToAdd : canvasCopy.guide.dragToAdd}
    </span>
  );
}

function Divider() {
  return <span aria-hidden="true" className="mx-0.5 h-4 w-px bg-[var(--border-subtle)]" />;
}

interface PaletteProps {
  kind: AddableKind;
  label: string;
  icon: React.ReactNode;
  disabled: boolean;
  onAdd: (kind: AddableKind) => void;
}

/** 可拖入画布也可点击落在视口中心的"零件"（触摸设备上 HTML5 draggable 不可靠，点按才是可靠路径）。 */
function PaletteItem({ kind, label, icon, disabled, onAdd }: PaletteProps) {
  return (
    <button
      type="button"
      draggable={!disabled}
      disabled={disabled}
      title={`${label}：${canvasCopy.guide.dragToAdd}`}
      aria-label={`${canvasCopy.toolbar.dragHint.split('，')[0]} ${label}`}
      data-testid={`wf-palette-${kind}`}
      onDragStart={(event) => {
        event.dataTransfer.setData(DRAG_KIND_MIME, kind);
        event.dataTransfer.effectAllowed = 'copy';
      }}
      onClick={() => onAdd(kind)}
      className={cn(
        'inline-flex h-6 cursor-grab items-center gap-1 rounded-[var(--radius-sm)] border border-transparent px-1.5 text-[12px]',
        'text-[var(--text-secondary)] transition-colors duration-[var(--dur-fast)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]',
        'disabled:cursor-not-allowed disabled:opacity-40',
      )}
    >
      <Plus aria-hidden="true" className="size-3" />
      {icon}
      {label}
    </button>
  );
}

export function Toolbar(props: ToolbarProps) {
  const { readOnly, mode, canUndo, canRedo } = props;
  const t = canvasCopy.toolbar;
  const s = canvasCopy.shortcut;
  return (
    <div
      role="toolbar"
      aria-label={canvasCopy.canvasLabel}
      className="flex h-8 shrink-0 items-center gap-0.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2"
    >
      <ToolButton label={t.select} pressed={mode === 'select'} onClick={() => props.onMode('select')}>
        <MousePointer2 className="size-3.5" />
      </ToolButton>
      <ToolButton label={t.pan} hint="Space + 拖" pressed={mode === 'pan'} onClick={() => props.onMode('pan')}>
        <Hand className="size-3.5" />
      </ToolButton>
      <Divider />
      <PaletteItem kind="step" label={t.addStep} icon={null} disabled={readOnly} onAdd={props.onAdd} />
      <PaletteItem
        kind="gate"
        label={t.addGate}
        icon={<ShieldCheck aria-hidden="true" className="size-3" />}
        disabled={readOnly}
        onAdd={props.onAdd}
      />
      <PaletteItem
        kind="note"
        label={t.addNote}
        icon={<StickyNote aria-hidden="true" className="size-3" />}
        disabled={readOnly}
        onAdd={props.onAdd}
      />
      <Divider />
      <ToolButton
        label={t.undo}
        hint={s.undo}
        disabled={readOnly || !canUndo}
        disabledReason={readOnly ? canvasCopy.readOnlyBanner : copyWorkflow.feedback.undoEmpty}
        onClick={props.onUndo}
        testId="wf-undo"
      >
        <Undo2 className="size-3.5" />
      </ToolButton>
      <ToolButton
        label={t.redo}
        hint={s.redo}
        disabled={readOnly || !canRedo}
        disabledReason={readOnly ? canvasCopy.readOnlyBanner : copyWorkflow.feedback.redoEmpty}
        onClick={props.onRedo}
        testId="wf-redo"
      >
        <Redo2 className="size-3.5" />
      </ToolButton>
      <Divider />
      <ToolButton label={t.layout} disabled={readOnly} onClick={props.onLayout} testId="wf-layout">
        <LayoutGrid className="size-3.5" />
        <span className="hidden xl:inline">{t.layout}</span>
      </ToolButton>
      <ToolButton label={t.fit} onClick={props.onFit}>
        <Maximize2 className="size-3.5" />
      </ToolButton>
      <ToolButton label={t.zoomOut} onClick={() => props.onZoom(-1)}>
        <ZoomOut className="size-3.5" />
      </ToolButton>
      <ToolButton label={t.zoomIn} onClick={() => props.onZoom(1)}>
        <ZoomIn className="size-3.5" />
      </ToolButton>
      <span className="flex-1" />
      <TouchHint />
      <ToolButton label={t.search} hint={s.search} onClick={props.onSearch} testId="wf-search">
        <Search className="size-3.5" />
      </ToolButton>
    </div>
  );
}
