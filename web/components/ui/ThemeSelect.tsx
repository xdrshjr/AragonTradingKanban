'use client';

import { Blend } from 'lucide-react';

import { copy } from '@/lib/copy';
import { useUiStore } from '@/lib/store';

const MODES = ['dark', 'light', 'system'] as const;

/** 全站原生外观选择器，在紧凑视口保留完整触控区域。 */
export function ThemeSelect() {
  const theme = useUiStore((state) => state.theme);
  const setTheme = useUiStore((state) => state.setTheme);
  const labels = copy.appearance;
  return (
    <label className="theme-select" title={`${labels.label} · ${labels[theme]}`}>
      <Blend size={15} aria-hidden="true" />
      <select
        aria-label={labels.label}
        value={theme}
        onChange={(event) => {
          const mode = MODES.find((item) => item === event.target.value);
          if (mode) setTheme(mode);
        }}
      >
        {MODES.map((mode) => (
          <option key={mode} value={mode}>{labels[mode]}</option>
        ))}
      </select>
    </label>
  );
}
