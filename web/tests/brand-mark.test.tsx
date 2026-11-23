import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { AuthShell } from '@/components/auth/AuthShell';
import { BrandMark } from '@/components/ui/BrandMark';

describe('正式品牌图形', () => {
  it('认证品牌将图形与字标作为一个首页链接', () => {
    const { getByRole } = render(<AuthShell title="登录">表单</AuthShell>);
    const link = getByRole('link', { name: 'Aragon，返回首页' });
    expect(link).toHaveAttribute('href', '/');
    expect(link.querySelector('img')).toHaveAttribute('alt', '');
  });

  it('使用有明确尺寸的同源正式资产并保持装饰语义', () => {
    const { container } = render(<BrandMark size={28} />);
    const mark = container.querySelector('img')!;
    expect(mark).toHaveAttribute('src', '/brand/aragon-mark-128.png');
    expect(mark).toHaveAttribute('width', '28');
    expect(mark).toHaveAttribute('height', '28');
    expect(mark).toHaveAttribute('alt', '');
    expect(mark).toHaveAttribute('aria-hidden', 'true');
  });
});
