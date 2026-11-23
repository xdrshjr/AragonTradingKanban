/**
 * Theme: dark / light / system, persisted and applied without a flash (§6.3).
 * The inline script in `layout.tsx` reads the same key before paint.
 */

export type ThemeMode = 'dark' | 'light' | 'system';
export type ResolvedTheme = 'dark' | 'light';

export const THEME_KEY = 'aragon.theme.v1';
export const LAYOUT_KEY = 'aragon.layout.v1';

const LIGHT_QUERY = '(prefers-color-scheme: light)';
const CANVAS = { dark: '#0b0c0e', light: '#fbfaf7' };

function getStorage(): Storage | undefined {
  try {
    return typeof window === 'undefined' ? undefined : window.localStorage;
  } catch {
    return undefined;
  }
}

function getThemeMedia(): MediaQueryList | undefined {
  try {
    return typeof window === 'undefined'
      ? undefined : window.matchMedia?.(LIGHT_QUERY);
  } catch {
    return undefined;
  }
}

export function systemTheme(): ResolvedTheme {
  return getThemeMedia()?.matches ? 'light' : 'dark';
}

export function resolveTheme(mode: ThemeMode): ResolvedTheme {
  return mode === 'system' ? systemTheme() : mode;
}

export function readTheme(): ThemeMode {
  try {
    const stored = getStorage()?.getItem(THEME_KEY);
    return stored === 'light' || stored === 'system' ? stored : 'dark';
  } catch {
    return 'dark';
  }
}

export function applyTheme(mode: ThemeMode): ResolvedTheme {
  const resolved = resolveTheme(mode);
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
    document.getElementById('theme-color')
      ?.setAttribute('content', CANVAS[resolved]);
  }
  return resolved;
}

export function writeTheme(mode: ThemeMode): ResolvedTheme {
  try {
    getStorage()?.setItem(THEME_KEY, mode);
  } catch {
    // 存储被禁用或已满时，当页仍可切换。
  }
  return applyTheme(mode);
}

/** 仅监听本地偏好和系统配色的变化，返回解绑函数。 */
export function subscribeTheme(onStorage: () => void, onSystem: () => void) {
  const storage = getStorage();
  const media = getThemeMedia();
  const changed = (event: StorageEvent) => {
    if (event.storageArea !== storage) return;
    if (event.key === null || event.key === THEME_KEY) onStorage();
  };
  if (storage) window.addEventListener('storage', changed);
  media?.addEventListener?.('change', onSystem);
  return () => {
    if (storage) window.removeEventListener('storage', changed);
    media?.removeEventListener?.('change', onSystem);
  };
}

/** 服务端输出静态脚本，首次绘制前同步根节点与浏览器主题色。 */
export const themeBootstrapScript = `(function(){
  var light=false;
  try {
    var m=localStorage.getItem('${THEME_KEY}');
    light=m==='light'||(m==='system'&&window.matchMedia('(prefers-color-scheme: light)').matches);
  } catch(e){}
  var r=light?'light':'dark',root=document.documentElement;
  root.dataset.theme=r;
  root.style.colorScheme=r;
  var meta=document.getElementById('theme-color');
  if(!meta){
    meta=document.createElement('meta');
    meta.id='theme-color';
    meta.name='theme-color';
    document.head.appendChild(meta);
  }
  meta.content=light?'#fbfaf7':'#0b0c0e';
})();`;

/** Applies persisted layout tokens before hydration so the grid never jumps. */
export const layoutBootstrapScript = `(function(){try{var raw=localStorage.getItem('${LAYOUT_KEY}');var s=raw?JSON.parse(raw):{};var r=document.documentElement;var rail=typeof s.railPx==='number'&&s.railPx>=200?Math.min(400,s.railPx):Math.min(400,Math.max(200,Math.round(window.innerWidth*0.15)));var f=typeof s.klineFraction==='number'?s.klineFraction:0.4;var rem=Math.max(0,window.innerWidth-rail);r.style.setProperty('--rail-w',rail+'px');r.style.setProperty('--kline-w',Math.round(rem*f)+'px');r.style.setProperty('--report-w',Math.round(rem*(1-f))+'px');}catch(e){}})();`;
