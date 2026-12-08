import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { copyAuthPages } from '@/lib/copy.authPages';

/**
 * 缺陷 2：找回密码页把「向管理员索取邀请码」写进验证码说明（spec §3.2 / AC-RC-1~5）。
 *
 * 关键认识（评审 R-02）：**"改必填"修不好这个缺陷**。邀请码那句话是
 * `copyAuthPages.captcha.hint` 这个**全局默认值**，而 `CaptchaField` 用
 * `hint ?? text.hint` 兜底 —— 连 `login` 都在吃它。所以：
 *
 * * 直接修复 = 默认值中性化（AC-RC-3）；
 * * 结构性预防 = `hint` 改必填 + 三处显式传值（AC-RC-4），防的是**下一次**同类缺陷。
 *
 * 两件事都要做，但只能用后者当"已修复"的证据就错了。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

const FORMS = {
  login: source('components/auth/LoginForm.tsx'),
  register: source('components/auth/RegisterForm.tsx'),
  recover: source('components/auth/RecoverForm.tsx'),
};

describe('验证码说明的语境（AC-RC-1~3 / AC-RC-5）', () => {
  it('★AC-RC-3：全局默认值里既没有「邀请码」也没有「管理员」', () => {
    const hint = copyAuthPages.captcha.hint;
    expect(hint).not.toContain('邀请码');
    expect(hint).not.toContain('管理员');
    // 中性句仍然说清"不区分大小写"与"可以换一张"这两件事实。
    expect(hint).toContain('不区分大小写');
    expect(hint).toContain('换一张');
  });

  it('★AC-RC-1：找回密码页的验证码说明不含「邀请码」', () => {
    expect(copyAuthPages.recover.captchaHint).not.toContain('邀请码');
    // 与中性默认值同义是**刻意**的：显式声明"我不需要额外那句话"。
    expect(copyAuthPages.recover.captchaHint).toBe(copyAuthPages.captcha.hint);
  });

  it('★AC-RC-2：注册页的说明**含**「邀请码」（那句话只属于注册语境）', () => {
    expect(copyAuthPages.register.captchaHint).toContain('邀请码');
  });

  it('★AC-RC-5：登录页保留它自己那句（多次失败），不继承注册语义', () => {
    expect(copyAuthPages.login.captchaHint).toContain('多次登录失败');
    expect(copyAuthPages.login.captchaHint).not.toContain('邀请码');
  });

  it('★AC-RC-5b：整份 authPages 文案里，只有注册段出现「邀请码」语境', () => {
    const hintKeys = [
      copyAuthPages.captcha.hint,
      copyAuthPages.login.captchaHint,
      copyAuthPages.register.captchaHint,
      copyAuthPages.recover.captchaHint,
    ];
    const withInvite = hintKeys.filter((hint) => hint.includes('邀请码'));
    expect(withInvite).toEqual([copyAuthPages.register.captchaHint]);
  });
});

describe('三个调用点都显式传 hint（AC-RC-4）', () => {
  /** 取 `<CaptchaField` 之后 20 行，断言其中出现 `hint={text.captchaHint}`。 */
  function captchaHintLine(text: string): boolean {
    const lines = text.split('\n');
    const start = lines.findIndex((line) => line.includes('<CaptchaField'));
    if (start < 0) return false;
    return lines
      .slice(start, start + 20)
      .some((line) => line.includes('hint={text.captchaHint}'));
  }

  it('★AC-RC-4：三个表单的 `<CaptchaField` 内都有 `hint={text.captchaHint}`', () => {
    for (const [name, text] of Object.entries(FORMS)) {
      expect(captchaHintLine(text), `${name} 没有显式传 hint`).toBe(true);
    }
  });

  it('★AC-RC-4b：`CaptchaField` 的 hint 已必填，且不再有 `?? text.hint` 兜底', () => {
    const field = source('components/auth/CaptchaField.tsx');
    expect(field).toContain('hint: React.ReactNode;');
    expect(field).not.toContain('hint?: React.ReactNode;');
    expect(field).not.toContain('?? text.hint');
  });
});
