// Форматирование чисел и текста для русского интерфейса. Без зависимостей.
export const $ = s => document.querySelector(s);
export const NBSP = ' ';

const int = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 });
export const fmt = n => (n == null ? '—' : int.format(Math.round(n)).replace(/\s/g, NBSP));
export const fm2 = (x, d = 2) =>
  new Intl.NumberFormat('ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d }).format(x);
export const pct = (x, d = 2) => fm2(x * 100, d) + NBSP + '%';
// После перерисовки через innerHTML фокус теряется: переносим его на новый элемент.
export const focusOn = sel => {
  const e = document.querySelector(sel);
  if (!e) return;
  if (!e.matches('button,a,select,input,summary,[tabindex]')) e.setAttribute('tabindex', '-1');
  e.focus({ preventScroll: false });
};
export const sz = a => `${a[0]}${NBSP}×${NBSP}${a[1]}${NBSP}мм`;
export const esc = s =>
  String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
