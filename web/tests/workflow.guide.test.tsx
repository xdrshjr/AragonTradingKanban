import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { GUIDE_SEEN_KEY, EditorGuide } from '@/components/workflow/EditorGuide';
import { EDITOR_SHORTCUTS, canvasCopy } from '@/lib/workflow/copy.canvas';

/**
 * 迭代 3 / AC-V14、V15（`workflow-entry-visibility` §11.3.6）：
 * 首访三步引导、关闭后持久、`?` 打开速查，且速查键位与单一真源对表。
 */

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  window.localStorage.clear();
});

describe('EditorGuide 首访引导（AC-V14）', () => {
  it('首次进入（无 seen 键、画布几乎空白）出现三步引导', () => {
    render(<EditorGuide nodeCount={1} />);
    const guide = screen.getByTestId('wf-guide');
    expect(guide).toBeInTheDocument();
    expect(guide).toHaveTextContent(canvasCopy.guide.step1);
    expect(guide).toHaveTextContent(canvasCopy.guide.step3);
  });

  it('点「知道了」写入 seen，再渲染不出现', async () => {
    const first = render(<EditorGuide nodeCount={1} />);
    await userEvent.click(screen.getByTestId('wf-guide-dismiss'));
    expect(window.localStorage.getItem(GUIDE_SEEN_KEY)).toBe('1');
    expect(screen.queryByTestId('wf-guide')).toBeNull();
    first.unmount();

    render(<EditorGuide nodeCount={1} />);
    expect(screen.queryByTestId('wf-guide')).toBeNull();
  });

  it('画布已有内容时不打扰（nodeCount > 1）', () => {
    render(<EditorGuide nodeCount={5} />);
    expect(screen.queryByTestId('wf-guide')).toBeNull();
  });
});

describe('快捷键速查（AC-V15）', () => {
  it('按 ? 打开速查', async () => {
    render(<EditorGuide nodeCount={0} />);
    await userEvent.keyboard('?');
    expect(await screen.findByTestId('wf-shortcuts')).toBeInTheDocument();
  });

  it('速查列出的键位与单一真源 EDITOR_SHORTCUTS 完全一致（对表）', async () => {
    render(<EditorGuide nodeCount={0} />);
    await userEvent.keyboard('?');
    const dialog = await screen.findByTestId('wf-shortcuts');
    for (const item of EDITOR_SHORTCUTS) {
      expect(dialog).toHaveTextContent(item.keys);
      expect(dialog).toHaveTextContent(item.label);
    }
  });

  it('速查表覆盖 useEditorShortcuts 注册的四个组合键', () => {
    const keys = EDITOR_SHORTCUTS.map((item) => item.keys);
    for (const combo of ['⌘Z', '⌘⇧Z', '⌘J', '⌘⇧P']) expect(keys).toContain(combo);
  });
});
