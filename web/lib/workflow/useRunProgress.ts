'use client';

/**
 * 订阅一个 run 的 `/runs/{id}/events`（试运行与生产 run 共用同一条 SSE，无新事件类型，§10.5.2），
 * 用既有的 `generationReducer` 投影成进度状态。试运行面板与回放视图各自订阅一份，互不依赖——
 * 切走页签面板卸载不应让回放画布断流。
 */

import { useEffect, useReducer } from 'react';

import { generationReducer, initialGenerationState, type GenerationState } from '@/components/generation/useGenerationStream';
import { subscribeToRun } from '@/lib/sse';

export function useRunProgress(runId: string | null, enabled = true): GenerationState {
  const [state, dispatch] = useReducer(generationReducer, initialGenerationState);

  useEffect(() => {
    if (!runId || !enabled) return undefined;
    dispatch({ type: 'queued', runId });
    const stop = subscribeToRun(runId, {
      onEvent: (event) => dispatch({ type: 'event', event }),
      onReconnect: (attempt) => dispatch({ type: 'reconnect', attempt }),
    });
    return stop;
  }, [runId, enabled]);

  return state;
}
