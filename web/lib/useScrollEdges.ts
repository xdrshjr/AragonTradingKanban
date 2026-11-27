'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * 横向滚动容器的"左右还有内容"状态，用于渐隐遮罩（章节 Tab 条、宽表）。
 * `dep` 变化（例如 Tab 数量变了）时重新测量。
 */
export function useScrollEdges<T extends HTMLElement>(dep?: unknown) {
  const ref = useRef<T | null>(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  const update = useCallback(() => {
    const element = ref.current;
    if (!element) return;
    const left = element.scrollLeft > 1;
    const right = element.scrollLeft + element.clientWidth < element.scrollWidth - 1;
    setEdges((previous) => (previous.left === left && previous.right === right ? previous : { left, right }));
  }, []);

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    update();
    element.addEventListener('scroll', update, { passive: true });
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update);
    observer?.observe(element);
    return () => {
      element.removeEventListener('scroll', update);
      observer?.disconnect();
    };
  }, [update, dep]);

  return { ref, edges, update };
}
