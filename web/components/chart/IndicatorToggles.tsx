'use client';

import { cn } from '@/lib/cn';
import { getSeriesToken } from '@/lib/chartPalette';
import { copy } from '@/lib/copy';
import {
  DEFAULT_CHART_PREFERENCES,
  activePanels,
  loadChartPreferences,
  saveChartPreferences,
  setPanel,
  type ChartPreferences,
} from '@/lib/chartPreferences';
import { panelLabel } from '@/lib/indicatorStudio';

export interface IndicatorState {
  ma5: boolean;
  ma10: boolean;
  ma20: boolean;
  ma60: boolean;
  boll: boolean;
  volume: boolean;
}

const OPTIONS: {
  key: keyof IndicatorState; label: string;
}[] = [
  { key: 'ma5', label: 'MA5' },
  { key: 'ma10', label: 'MA10' },
  { key: 'ma20', label: 'MA20' },
  { key: 'ma60', label: 'MA60' },
  { key: 'boll', label: 'BOLL' },
  { key: 'volume', label: copy.chart.volume },
];

/** Toggle set the panel starts from before localStorage is consulted. */
export const DEFAULT_INDICATORS: IndicatorState = {
  ma5: DEFAULT_CHART_PREFERENCES.main.ma5,
  ma10: DEFAULT_CHART_PREFERENCES.main.ma10,
  ma20: DEFAULT_CHART_PREFERENCES.main.ma20,
  ma60: DEFAULT_CHART_PREFERENCES.main.ma60,
  boll: DEFAULT_CHART_PREFERENCES.main.boll,
  volume: DEFAULT_CHART_PREFERENCES.volume,
};

/** Keep the legacy API while reading the single versioned preference store. */
export function loadIndicators(): IndicatorState {
  const { main, volume } = loadChartPreferences();
  return {
    ma5: main.ma5, ma10: main.ma10,
    ma20: main.ma20, ma60: main.ma60,
    boll: main.boll, volume,
  };
}

/** Update only the six legacy switches without resetting newer preferences. */
export function saveIndicators(state: IndicatorState): void {
  const previous = loadChartPreferences();
  const { volume, ...main } = state;
  saveChartPreferences({
    ...previous, main: { ...previous.main, ...main }, volume,
  });
}

/**
 * 三槽位的紧凑入口：显示当前三个副图位，并可一键清空或恢复默认。
 * 详细选择在 `ChartSettings` 里做——工具栏只承担「我现在在看什么」。
 */
export function StudioSlotBar({
  preferences, onChange,
}: {
  preferences: ChartPreferences;
  onChange: (next: ChartPreferences) => void;
}) {
  const panels = activePanels(preferences);
  return (
    <div className="flex flex-wrap items-center gap-1"
      role="group" aria-label="副图位">
      {panels.map((panel, position) => (
        <button
          key={position}
          type="button"
          className={cn(
            'h-10 rounded-[var(--radius-sm)] border px-1.5 text-[11px]',
            panel
              ? 'border-[var(--border-strong)] bg-[var(--bg-surface-3)] '
                + 'text-[var(--text-primary)]'
              : 'border-dashed border-[var(--border-strong)] '
                + 'text-[var(--text-tertiary)]',
          )}
          aria-label={`副图位 ${position + 1}：${
            panel ? panelLabel(null, panel) : '未启用'}`}
          onClick={() => onChange(setPanel(preferences, position as 0 | 1 | 2, null))}
        >
          {panel ? panelLabel(null, panel) : '空'}
        </button>
      ))}
      <button
        type="button"
        className={cn(
          'h-10 rounded-[var(--radius-sm)] px-1.5 text-[11px]',
          'text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)]',
        )}
        onClick={() => onChange({
          ...preferences, panels: [...DEFAULT_CHART_PREFERENCES.panels],
          oscillator: DEFAULT_CHART_PREFERENCES.oscillator,
        })}
      >
        恢复默认
      </button>
    </div>
  );
}

export function IndicatorToggles({
  state,
  onChange,
}: {
  state: IndicatorState;
  onChange: (state: IndicatorState) => void;
}) {
  return (
    <div role="group" aria-label={copy.chart.indicators}
      className="flex flex-wrap items-center gap-1">
      {OPTIONS.map((option) => {
        const active = state[option.key];
        const key = option.key === 'boll' ? 'bollUpper' : option.key;
        return (
          <button
            key={option.key}
            type="button"
            aria-pressed={active}
            onClick={() => onChange({ ...state, [option.key]: !active })}
            className={cn(
              'flex h-10 items-center gap-1 rounded-[var(--radius-sm)]',
              'border px-1.5 text-[11px] transition-colors',
              active
                ? 'border-[var(--border-strong)] bg-[var(--bg-surface-3)] '
                  + 'text-[var(--text-primary)]'
                : 'border-transparent text-[var(--text-tertiary)] '
                  + 'hover:bg-[var(--bg-hover)]',
            )}
          >
            {key !== 'volume' ? (
              <span
                aria-hidden="true"
                className="size-1.5 rounded-full"
                style={{ background: active ? `var(${getSeriesToken(key)})`
                  : 'var(--border-strong)' }}
              />
            ) : null}
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
