// Главная: одна подтверждённая цифра и одна схема из реального примера (O028 · P0075).
// Если примера нет в загруженных данных — схема подписана как иллюстрация.
import { $, NBSP, pct, esc } from './format.js';
import * as api from './api.js';
import { st } from './state.js';

const EX = { order: 'O028', part: 'P0075' };
let cache = null;

function fact() {
  const c = st.S.plan_check;
  const src = st.S.open_data
    ? `текущий проверенный план рабочего места на открытом наборе кейса, validate.py — ошибок ${c.errors}. Это не результат на данных компании.`
    : `текущий проверенный план на загруженных файлах, validate.py — ошибок ${c.errors}.`;
  $('#homeFact').innerHTML = `<div class="metric-in"><span class="metric-num">${pct(c.coverage)}</span>
    <p><b>площади заказов закрыто остатками со склада</b><span>Источник: ${src}</span></p></div>`;
}

// Схема на тёмной подложке-чертеже: остаток с размерными линиями, деталь, первый рез и будущий кусок.
function figure(r, width) {
  const [W, H] = r.remnant.size, [px, py, pw, ph] = r.part_rect;
  const v = r.variants.find(x => x.key === (r.better || 'v'));
  const b = v.best, pc = b ? v.pieces[b.piece] : v.pieces[0];
  const k = W / Math.max(260, Math.min(520, width)), fs = 14 * k, pad = 34 * k;
  const dim = (x1, y1, x2, y2, label, vert) => {
    const t = 5 * k, mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    return `<g class="dim"><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>` +
      (vert ? `<line x1="${x1 - t}" y1="${y1}" x2="${x1 + t}" y2="${y1}"/><line x1="${x2 - t}" y1="${y2}" x2="${x2 + t}" y2="${y2}"/>`
            : `<line x1="${x1}" y1="${y1 - t}" x2="${x1}" y2="${y1 + t}"/><line x1="${x2}" y1="${y2 - t}" x2="${x2}" y2="${y2 + t}"/>`) +
      `<text ${vert ? `transform="translate(${mx - 9 * k} ${my}) rotate(-90)" x="0" y="0"` : `x="${mx}" y="${my - 8 * k}"`} text-anchor="middle" style="font-size:${fs * 0.9}px">${label}</text></g>`;
  };
  let s = `<svg viewBox="${-pad} ${-pad} ${W + pad + 8 * k} ${H + pad + 30 * k}" role="img" aria-labelledby="homeFigCap">`;
  s += dim(0, -16 * k, W, -16 * k, `${W} мм`) + dim(-16 * k, 0, -16 * k, H, `${H} мм`, true);
  // та же штриховка стекла, что на схемах заказа
  s += `<defs><pattern id="hg" width="${12 * k}" height="${12 * k}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
       `<rect width="${12 * k}" height="${12 * k}" fill="#14212a"/><line x1="0" y1="0" x2="0" y2="${12 * k}" stroke="#5d94b3" stroke-opacity=".28" stroke-width="${2 * k}"/></pattern></defs>`;
  s += `<rect x="0" y="0" width="${W}" height="${H}" fill="url(#hg)" stroke="#d5d9da" stroke-width="${1.5 * k}"/>`;
  s += `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="#0050c0"/>`;
  s += `<text x="${px + pw / 2}" y="${py + ph / 2 - fs * 0.25}" text-anchor="middle" fill="#fff" style="font-size:${fs * 1.15}px;font-weight:700">${esc(r.part)} · деталь заказа</text>`;
  s += `<text x="${px + pw / 2}" y="${py + ph / 2 + fs * 1.15}" text-anchor="middle" fill="#dbe6ff" style="font-size:${fs}px">${r.size[0]} × ${r.size[1]} мм</text>`;
  if (pc) {
    const [x, y, w, h] = pc.rect;
    s += `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#5d94b3" fill-opacity=".28" stroke="#8fc0dc" stroke-width="${2 * k}" stroke-dasharray="${7 * k} ${5 * k}"/>`;
    const lab = w > fs * 8 ? 'будущий кусок' : 'кусок';
    s += `<text x="${x + w / 2}" y="${y + h / 2 - fs * 0.25}" text-anchor="middle" fill="#fff" style="font-size:${fs}px;font-weight:700">${lab}</text>`;
    s += `<text x="${x + w / 2}" y="${y + h / 2 + fs * 1.15}" text-anchor="middle" fill="#cfe3ee" style="font-size:${fs}px">${pc.size[0]} × ${pc.size[1]}</text>`;
  }
  for (const [x0, y0, x1, y1] of v.cuts.slice(0, 1)) {
    s += `<line x1="${x0}" y1="${y0 - 10 * k}" x2="${x1}" y2="${y1 + 10 * k}" stroke="#f2f4f5" stroke-width="${2 * k}"/>`;
    s += `<text x="${x0}" y="${y1 + 10 * k + fs * 1.1}" text-anchor="middle" fill="#f2f4f5" style="font-size:${fs * 0.85}px;font-weight:600">1-й рез</text>`;
  }
  s += '</svg>';
  const tail = b && b.kind === 'save'
    ? ` В него войдёт ${esc(b.part)} из ${esc(b.order)}, и остаток ${esc(b.saved)} останется целым.`
    : b ? ` В него войдёт ${esc(b.part)} из ${esc(b.order)}.` : '';
  return `${s}<figcaption id="homeFigCap"><span class="fig-tag">Реальный пример · ${esc(r.order)}</span>
    Остаток ${esc(r.remnant.id)}. ${esc(v.title)} оставляет кусок ${pc.size[0]} × ${pc.size[1]}${NBSP}мм.${tail} Предпросмотр: нужен обмер.</figcaption>`;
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
    fig.innerHTML = cache.status === 'ok' ? figure(cache, fig.clientWidth - 40) : illustration();
  } catch { fig.innerHTML = illustration(); }
}

export const resetHome = () => { cache = null; };
