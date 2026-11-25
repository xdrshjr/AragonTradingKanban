import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { GenerationOverlay } from '@/components/generation/GenerationOverlay';
import { RunStatusBadge } from '@/components/shell/RunStatusBadge';
import { copy } from '@/lib/copy';
import { initialGenerationState } from '@/components/generation/useGenerationStream';

/**
 * ★A1′：**兜底态不许撒谎**。
 *
 * 病史：`/capabilities` 撞上 8 秒 SSR 上限时，`web/app/[symbol]/page.tsx` 的 `catch`
 * 返回 `agentMode:'mock'` + `degradedReason:'aragon_unavailable'`，于是首屏横幅逐字显示
 * 「示例模式 · 未安装 aragon CLI」——一个**具体而虚假**的原因（引擎一直是好的）。
 * 这些用例钉住的是"没测到就说没测到"，而不是"哪个状态字符串好看"。
 */

const generation = {
  state: initialGenerationState,
  isActive: false,
  start: vi.fn(),
  cancel: vi.fn(),
  reset: vi.fn(),
} as never;

describe('RunStatusBadge：未知态', () => {
  it('agentMode=unknown 显示中性文案，且**不出现**任何具体原因', () => {
    render(<RunStatusBadge generation={generation} agentMode="unknown" canProbe />);
    expect(screen.getByTestId('engine-status-unknown')).toBeInTheDocument();
    expect(screen.getByText(copy.capabilities.unknown)).toBeInTheDocument();
    // 这就是那条假横幅的两个字面量：一个都不许出现。
    expect(screen.queryByText(/示例模式/)).toBeNull();
    expect(screen.queryByText(new RegExp(copy.capabilities.reason.aragon_unavailable!))).toBeNull();
  });

  it('中性态可点"重新检测"（恢复路径是确定的，不靠用户猜刷新）', async () => {
    const user = userEvent.setup();
    const onReprobe = vi.fn();
    render(
      <RunStatusBadge
        generation={generation}
        agentMode="unknown"
        canProbe
        onReprobe={onReprobe}
      />,
    );
    await user.click(screen.getByTestId('engine-status-unknown'));
    expect(onReprobe).toHaveBeenCalledTimes(1);
  });

  it('检测进行中时显示进度文案且不再重复触发', async () => {
    const user = userEvent.setup();
    const onReprobe = vi.fn();
    render(
      <RunStatusBadge
        generation={generation}
        agentMode="unknown"
        canProbe
        onReprobe={onReprobe}
        reprobing
      />,
    );
    const button = screen.getByTestId('engine-status-unknown');
    expect(button).toHaveTextContent(copy.capabilities.reprobing);
    await user.click(button);
    expect(onReprobe).not.toHaveBeenCalled();
  });
});

describe('GenerationOverlay：未知态既不谎报示例，也不谎报真实', () => {
  function props(agentMode: 'real' | 'mock' | 'unknown') {
    return {
      state: { ...initialGenerationState, phase: 'error' as const, errorCode: 'agent_error' },
      onCancel: vi.fn(),
      onDismiss: vi.fn(),
      onRetry: vi.fn(),
      agentMode,
    };
  }

  it("agentMode='unknown' 用的是那一句中性话", () => {
    render(<GenerationOverlay {...props('unknown')} />);
    expect(screen.getByText(new RegExp(copy.generation.unknownNotice))).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(copy.generation.mockNotice))).toBeNull();
    expect(screen.queryByText(new RegExp(copy.generation.realNotice))).toBeNull();
  });
});
