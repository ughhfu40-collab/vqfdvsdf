// Главная: одна подтверждённая цифра и одна схема из реального примера (O028 · P0075).
// Если примера нет в загруженных данных — схема подписана как иллюстрация.
import { $, NBSP, pct, esc } from './format.js';
import * as api from './api.js';
import { st } from './state.js';

const EX = { order: 'O028', part: 'P0075' };
let cache = null;

function fact() {
  const c = st.S.plan_check;
  $('#homeFact').innerHTML = st.S.open_data
    ? `<b>${pct(c.coverage)}</b> площади заказов закрыто остатками на открытом наборе кейса, validate.py — ошибок ${c.errors}. Это не результат на данных компании.`
    : `<b>${pct(c.coverage)}</b> площади заказов закрыто остатками на загруженных файлах. Раскрой проверен validate.py: ошибок ${c.errors}.`;
}

// Схема на тёмной подложке: остаток, деталь, линия первого реза и будущий кусок.
function figure(r, width) {
  const [W, H] = r.remnant.size, [px, py, pw, ph] = r.part_rect;
  const v = r.variants.find(x => x.key === (r.better || 'v'));
  const b = v.best, pc = b ? v.pieces[b.piece] : v.pieces[0];
  const k = W / Math.max(240, Math.min(460, width)), fs = 14 * k; // подписи ~14 px при любой ширине
  let s = `<svg viewBox="${-6 * k} ${-6 * k} ${W + 12 * k} ${H + 12 * k}" role="img" aria-labelledby="homeFigCap">`;
  s += `<rect x="0" y="0" width="${W}" height="${H}" fill="#1b2832" stroke="#d5d9da" stroke-width="${1.5 * k}"/>`;
  s += `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="#0050c0"/>`;
  s += `<text x="${px + pw / 2}" y="${py + ph / 2 - fs * 0.2}" text-anchor="middle" fill="#fff" style="font-size:${fs}px;font-weight:650">${esc(r.part)}</text>`;
  s += `<text x="${px + pw / 2}" y="${py + ph / 2 + fs * 1.1}" text-anchor="middle" fill="#fff" style="font-size:${fs}px">деталь ${r.size[0]}×${r.size[1]}</text>`;
  if (pc) {
    const [x, y, w, h] = pc.rect;
    s += `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#5d94b3" fill-opacity=".22" stroke="#5d94b3" stroke-width="${2 * k}" stroke-dasharray="${6 * k} ${4 * k}"/>`;
    s += `<text x="${x + w / 2}" y="${y + h / 2 - fs * 0.2}" text-anchor="middle" fill="#fff" style="font-size:${fs}px;font-weight:650">${w > fs * 8 ? 'будущий кусок' : 'кусок'}</text>`;
    s += `<text x="${x + w / 2}" y="${y + h / 2 + fs * 1.1}" text-anchor="middle" fill="#d5d9da" style="font-size:${fs}px">${pc.size[0]}×${pc.size[1]}</text>`;
  }
  s += '</svg>';
  const tail = b && b.kind === 'save'
    ? ` В него встанет ${esc(b.part)} из ${esc(b.order)}, и ${esc(b.saved)} останется целым — после обмера.`
    : b ? ` В него встанет ${esc(b.part)} из ${esc(b.order)} — после обмера.` : '';
  return `${s}<figcaption id="homeFigCap"><b>${esc(r.order)} · ${esc(r.part)}</b> на остатке ${esc(r.remnant.id)} ${W}×${H}${NBSP}мм. ${esc(v.title)} оставляет кусок ${pc.size[0]}×${pc.size[1]}${NBSP}мм.${tail}</figcaption>`;
}

// Иллюстрация, если примера нет в текущих данных: без чисел, которые нельзя подтвердить.
function illustration() {
  return `<svg viewBox="0 0 480 240" role="img" aria-labelledby="homeFigCap">
    <rect x="1" y="1" width="478" height="238" fill="#1b2832" stroke="#d5d9da" stroke-width="1.5"/>
    <rect x="8" y="8" width="300" height="170" fill="#0050c0"/>
    <text x="158" y="98" text-anchor="middle" fill="#fff" style="font-size:15px;font-weight:650">деталь</text>
    <rect x="320" y="8" width="152" height="224" fill="#5d94b3" fill-opacity=".22" stroke="#5d94b3" stroke-width="2" stroke-dasharray="6 4"/>
    <text x="396" y="124" text-anchor="middle" fill="#fff" style="font-size:15px;font-weight:650">будущий кусок</text></svg>
    <figcaption id="homeFigCap">Иллюстрация: деталь и кусок, который останется после первого реза.</figcaption>`;
}

export async function renderHome() {
  fact();
  const fig = $('#homeFig');
  const has = st.S.orders.some(o => o.id === EX.order);
  if (!has) { fig.innerHTML = illustration(); return; }
  try {
    if (!cache) cache = await api.secondLife(EX.part);
    fig.innerHTML = cache.status === 'ok' ? figure(cache, fig.clientWidth - 48) : illustration();
  } catch { fig.innerHTML = illustration(); }
}

export const resetHome = () => { cache = null; };
