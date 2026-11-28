// «Цена выбора»: отрисовка двух планов раскроя в одном масштабе и состояний без сравнения.
import { $, NBSP, fmt, fm2, pct, sz, esc, focusOn } from './format.js';
import * as api from './api.js';
import { st, ui, cur } from './state.js';

let SCALE = 0.2; // px на мм — одна шкала для всех схем на экране

// Высота схем подбирается под окно, чтобы схемы, разница и кнопка помещались без прокрутки.
const schemeH = () => (innerHeight <= 820 ? 150 : innerHeight <= 940 ? 185 : 240);

export function hatch(k = 1, id = 'h') {
  const a = 7 * k, w = 2 * k;
  return `<defs><pattern id="${id}" width="${a}" height="${a}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
    `<rect width="${a}" height="${a}" fill="#eef2f4"/><line x1="0" y1="0" x2="0" y2="${a}" stroke="#6b7280" stroke-width="${w}"/></pattern></defs>`;
}

// Схема одного остатка: контур, обрезь 5 мм пунктиром, детали по координатам из движка.
export function scheme(r, o = {}) {
  const [W, H] = r.size, w = Math.round(W * SCALE), h = Math.round(H * SCALE), k = 1 / SCALE;
  const pid = `h-${o.id}-${r.id}`;
  let s = `<svg width="${w}" height="${h}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="cap-${o.id}-${r.id}">${hatch(k, pid)}`;
  s += `<rect x="0" y="0" width="${W}" height="${H}" fill="var(--glass)" stroke="var(--ink-2)" stroke-width="${1.5 * k}"/>`;
  s += `<rect x="5" y="5" width="${W - 10}" height="${H - 10}" fill="none" stroke="var(--ink-2)" stroke-dasharray="${4 * k} ${3 * k}" stroke-width="${k}"/>`;
  for (const p of r.parts) {
    const [pw, ph] = p.size, pw2 = p.rot ? ph : pw, ph2 = p.rot ? pw : ph;
    const isFocus = p.part === o.focus, isMoved = o.changed && o.changed.has(p.part) && !isFocus;
    const fill = isFocus ? 'var(--accent)' : isMoved ? `url(#${pid})` : 'var(--part)';
    s += `<rect x="${p.x}" y="${p.y}" width="${pw2}" height="${ph2}" fill="${fill}" stroke="var(--ink)" stroke-width="${(isMoved ? 2 : 1) * k}"/>`;
    const fs = 13 * k, fits1 = pw2 > fs * 5.2 && ph2 > fs * 1.6, fits2 = ph2 > fs * 3.2 && pw2 > fs * 6.5;
    if (!fits1) continue;
    const col = isFocus ? '#fff' : 'var(--ink)', cx = p.x + pw2 / 2, cy = p.y + ph2 / 2;
    if (isMoved) s += `<rect x="${cx - fs * 3.3}" y="${cy - (fits2 ? fs * 1.35 : fs * 0.75)}" width="${fs * 6.6}" height="${fits2 ? fs * 2.7 : fs * 1.5}" fill="var(--surface)" opacity=".92"/>`;
    s += `<text x="${cx}" y="${fits2 ? cy - fs * 0.25 : cy + fs * 0.35}" text-anchor="middle" fill="${col}" style="font-size:${fs}px"><tspan font-weight="600">${p.part}</tspan></text>`;
    if (fits2) s += `<text x="${cx}" y="${cy + fs * 1.05}" text-anchor="middle" fill="${col}" style="font-size:${fs}px">${pw}×${ph}</text>`;
  }
  s += '</svg>';
  const contents = r.parts.map(p => `${p.part} (${p.order}) ${p.size[0]}×${p.size[1]}`).join(', ') || 'пусто';
  const res = (r.reserved || []).map(x => ` · ${x.status === 'used' ? 'списан' : 'резерв'} под ${x.order}`).join('');
  return `<figure class="scheme" style="inline-size:${Math.max(w, 140)}px">${s}<figcaption id="cap-${o.id}-${r.id}">` +
    `<b>${r.id}</b> · ${sz(r.size)}<br><span class="muted">${esc(r.place)}${r.defect ? ' · с дефектом' : ''}${res}</span>` +
    `<span class="sr">. На остатке: ${esc(contents)}</span></figcaption></figure>`;
}

// Одна шкала на оба плана: остатки плана в ряд, ширина колонки — общий предел.
function setScale(groups) {
  const plan = document.querySelector('.plan');
  const avail = (plan ? plan.clientWidth : 520) - 34;
  let s = 1;
  for (const g of groups) {
    const sumW = g.reduce((a, r) => a + r.size[0], 0), gaps = 16 * (g.length - 1);
    const row = (avail - gaps) / sumW;
    s = Math.min(s, row >= 0.16 ? row : avail / Math.max(...g.map(r => r.size[0])));
  }
  const maxH = Math.max(...groups.flat().map(r => r.size[1]));
  SCALE = Math.min(s, schemeH() / maxH, 0.32);
}
const scaleOne = r => (SCALE = Math.min(0.32, schemeH() / r.size[1], 500 / r.size[0]));

export async function runCompare(part, A, B, seed, timeLimit) {
  const el = $('#choice');
  el.setAttribute('aria-busy', 'true');
  el.innerHTML = `<h2 id="choiceTitle">Цена выбора</h2><p class="muted" style="margin-block-start:var(--s2)">Строю два плана раскроя и проверяю их validate.py…</p>`;
  st.sel = null;
  try { st.cmp = await api.compare(part, A, B, seed, timeLimit); }
  catch (e) { st.cmp = { status: 'unavailable', reason: e.message, part, A, B }; }
  st.cmp.seed = seed; st.view = 'compare';
  el.setAttribute('aria-busy', 'false');
  renderChoice(); ui.renderAction();
}

function controls() {
  const f = cur(), { cmp } = st;
  const opt = v => f.candidates.map(c => `<option value="${c.id}" ${c.id === v ? 'selected' : ''}>${c.id} · ${c.size[0]}×${c.size[1]} · ${esc(c.place)}</option>`).join('');
  return `<div class="ctl"><label class="cap" for="selA">Остаток A</label><select id="selA">${opt(cmp.A)}</select>` +
    `<label class="cap" for="selB">Остаток B</label><select id="selB">${opt(cmp.B)}</select><button class="btn-2" id="cmpBtn">Сравнить</button></div>`;
}
function bindControls() {
  const b = $('#cmpBtn');
  if (!b) return;
  b.onclick = () => {
    const A = $('#selA').value, B = $('#selB').value;
    if (A === B) { $('#cmpMsg').textContent = 'Выберите два разных остатка.'; return; }
    ui.runCompare(st.focus, A, B, 1).then(() => focusOn('#choiceTitle'));
  };
}

export function renderChoice() {
  const el = $('#choice'), f = cur(), { cmp, S } = st;
  st.reco = '';
  if (st.view === 'none') {
    el.innerHTML = `<h2 id="choiceTitle">Цена выбора</h2><p style="margin-block-start:var(--s2)">Подходящих остатков на складе нет: деталь ${f.part} режем из нового листа 3210${NBSP}×${NBSP}2250${NBSP}мм. Сравнивать нечего.</p>`;
    return;
  }
  if (st.view === 'one') {
    const r = f.baseline || f.candidates[0];
    scaleOne(r);
    el.innerHTML = `<h2 id="choiceTitle">Цена выбора</h2>
    <p style="margin-block:var(--s2) var(--s4)">Деталь ${f.part} помещается только в остаток <b>${r.id}</b> — сравнивать не с чем.</p>
    <div class="schemes">${scheme(r, { focus: f.part, id: 'one' })}</div>`;
    return;
  }
  if (cmp.status === 'unavailable') {
    const b = f.baseline;
    if (b) scaleOne(b);
    el.innerHTML = `<div class="compare-head"><h2 id="choiceTitle">Цена выбора: ${cmp.part}</h2>${controls()}</div>
    <div class="notice" role="alert"><p><b>Сравнить планы не удалось.</b> ${esc(cmp.reason)}</p>
    <p style="margin-block-start:var(--s1)">Действует ранее проверенный план: ${pct(S.plan_check.coverage)} площади со склада, ошибок ${S.plan_check.errors}. Выберите другой остаток для сравнения или оставьте план как есть.</p></div>
    ${b ? `<h3 style="margin-block:var(--s4) var(--s2)">Остаток по проверенному плану</h3><div class="schemes">${scheme(b, { focus: f.part, id: 'base' })}</div>` : ''}
    <p class="cap" id="cmpMsg" role="status"></p>`;
    bindControls();
    return;
  }

  const changed = new Set(cmp.affected.map(x => x.part));
  const lab = t => (t === 'A' ? cmp.A : cmp.B);
  const other = t => (t === 'A' ? 'B' : 'A');
  if (!st.sel || !cmp[st.sel]) st.sel = cmp.better || (f.baseline && f.baseline.id === cmp.B ? 'B' : 'A');
  const sel = st.sel, order = cmp.better === 'A' ? ['A', 'B'] : cmp.better === 'B' ? ['B', 'A'] : ['A', 'B'];
  const show = t => Object.keys(cmp.remnants).filter(r => r === lab(t) || cmp.views[t][r].parts.some(p => changed.has(p.part)));
  setScale([show('A').map(r => cmp.views.A[r]), show('B').map(r => cmp.views.B[r])]);
  const others = cmp.affected.filter(x => x.part !== cmp.part);
  const where = (x, t) => (x['in_' + t] === 'NEW' ? 'новый лист' : x['in_' + t]);
  const dA = Math.abs(cmp.area_B_m2 - cmp.area_A_m2);

  // 1. Рекомендация и сумма
  let hero;
  if (cmp.status === 'same') {
    hero = `<div class="hero neutral"><div><span class="eyebrow">Цена выбора · ${cmp.part} из заказа ${cmp.order} помещается в ${cmp.A} и ${cmp.B}</span>
      <h2 id="choiceTitle">Разницы нет — берите любой остаток</h2></div>
      <div class="sum"><span class="money">0${NBSP}₸</span><span class="money-note">оба варианта закрывают со склада<br>${fm2(cmp.area_A_m2, 3)}${NBSP}м² этого стекла</span></div></div>`;
  } else {
    const b = cmp.better, tariff = Math.abs(cmp.delta_tg) / dA;
    hero = `<div class="hero"><div><span class="eyebrow">Цена выбора · ${cmp.part} из заказа ${cmp.order} помещается в ${cmp.A} и ${cmp.B}</span>
      <h2 id="choiceTitle">Рекомендуем взять ${lab(b)}</h2></div>
      <div class="sum"><span class="money">+${fmt(Math.abs(cmp.delta_tg))}${NBSP}₸</span>
      <span class="money-note">замещённого материала против ${lab(other(b))}<br>${fm2(dA, 3)}${NBSP}м² × ${fmt(tariff)}${NBSP}₸/м², materials.csv</span></div></div>`;
  }
  // 2. Переключатель и что меняется при выбранном варианте
  const sw = `<div class="switch" role="group" aria-label="Вариант для ${cmp.part}">${order.map(t =>
    `<button type="button" data-v="${t}" aria-pressed="${t === sel}">${lab(t)}${cmp.better === t ? ' · рекомендуем' : ''}</button>`).join('')}</div>`;
  const rows = others.map(x => {
    const to = where(x, sel), from = where(x, other(sel));
    return `<span class="chg"><b>${x.order}</b> · ${x.part} ${x.size[0]}×${x.size[1]}: ${from} → <span class="${to === 'новый лист' ? 'to-new' : ''}">${to}</span></span>`;
  }).join('');
  const changes = `<div class="changes">${sw}<span class="lab">Если взять ${lab(sel)} вместо ${lab(other(sel))}:</span>${rows || '<span>другие заказы не меняются</span>'}</div>`;
  // 3. Две схемы рядом в одном масштабе
  const card = t => {
    const lost = others.filter(x => x['in_' + t] === 'NEW');
    return `<article class="plan ${t === sel ? 'sel' : ''}" aria-labelledby="pt-${t}">
      <div class="plan-title"><h3 id="pt-${t}">Если взять ${lab(t)}</h3><span class="cap">${esc(cmp.remnants[lab(t)].place)}</span>${t === sel ? '<span class="rec-label">выбран</span>' : ''}</div>
      <div class="schemes">${show(t).map(r => scheme(cmp.views[t][r], { focus: cmp.part, changed, id: t })).join('')}</div>
      <p class="plan-state-line">${lost.length ? `На новый лист: <b>${lost.map(x => `${x.part} (${x.order})`).join(', ')}</b>` : 'Все показанные детали — со склада'} · со склада ${fm2(cmp['area_' + t + '_m2'], 3)}${NBSP}м²</p>
    </article>`;
  };
  // 4. Технические детали — в раскрытии
  const proofs = (cmp.proofs || []).map(p => `<li>Доказано: ${esc(p)}</li>`).join('');
  const vline = t => { const v = cmp.validation[t];
    return `<li>План «${lab(t)}»: validate.py — ошибок ${v.errors}, пропусков ${v.missing}, деталь ${cmp.part} стоит в ${lab(t)}: ${v.forced_ok ? 'да' : 'НЕТ'}; весь набор ${pct(v.coverage)} площади со склада; <code>${esc(v.csv)}</code></li>`; };
  el.innerHTML = `${hero}${changes}
  <div class="plans">${order.map(card).join('')}</div>
  <div class="below"><div class="legend" aria-hidden="true">
    <span><svg width="16" height="12"><rect width="16" height="12" fill="var(--accent)" stroke="var(--ink)"/></svg>деталь ${cmp.part}</span>
    <span><svg width="16" height="12">${hatch(1, 'h-leg')}<rect width="16" height="12" fill="url(#h-leg)" stroke="var(--ink)" stroke-width="2"/></svg>деталь, которая меняет место</span>
    <span><svg width="16" height="12"><rect width="16" height="12" fill="var(--part)" stroke="var(--ink)"/></svg>не меняется</span>
    <span>пунктир — обрезь 5${NBSP}мм · один масштаб</span></div>
  <details class="more"><summary>Проверка и формулы</summary>
    <ul class="note">${order.map(vline).join('')}${proofs}
    ${cmp.status === 'ok' ? `<li>Разница посчитана между двумя найденными планами: одинаковые заказы, склад и правила, ${fmt(cmp.iters)} итераций, seed ${cmp.seed}. Лучший возможный раскрой не доказан. Это стоимость нового стекла, которое не придётся резать, а не прибыль.</li>` : ''}
    <li>Переключение вариантов не меняет склад: резерв появляется только после кнопки «Выбрать».</li></ul>
    <div class="compare-head" style="margin-block:var(--s3) 0">${controls()}</div>
  </details></div>
  <p class="cap" id="cmpMsg" role="status"></p>`;
  el.querySelectorAll('.switch button').forEach(b => (b.onclick = () => {
    st.sel = b.dataset.v; renderChoice(); ui.renderAction();
    const nb = document.querySelector(`.switch button[data-v="${st.sel}"]`); if (nb) nb.focus();
  }));
  bindControls();
}
