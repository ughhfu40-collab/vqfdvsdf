// «Цена выбора»: отрисовка двух планов раскроя в одном масштабе и состояний без сравнения.
import { $, NBSP, fmt, fm2, pct, sz, esc, focusOn } from './format.js';
import * as api from './api.js';
import { st, ui, cur } from './state.js';

let compareRequest = 0;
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
  const suffix = `${o.id}-${encodeURIComponent(r.id)}`;
  const pid = `h-${suffix}`;
  let s = `<svg width="${w}" height="${h}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="cap-${suffix}">${hatch(k, pid)}`;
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
    s += `<text x="${cx}" y="${fits2 ? cy - fs * 0.25 : cy + fs * 0.35}" text-anchor="middle" fill="${col}" style="font-size:${fs}px"><tspan font-weight="600">${esc(p.part)}</tspan></text>`;
    if (fits2) s += `<text x="${cx}" y="${cy + fs * 1.05}" text-anchor="middle" fill="${col}" style="font-size:${fs}px">${pw}×${ph}</text>`;
  }
  s += '</svg>';
  const contents = r.parts.map(p => `${p.part} (${p.order}) ${p.size[0]}×${p.size[1]}`).join(', ') || 'пусто';
  const res = (r.reserved || []).map(x => ` · ${x.status === 'used' ? 'списан' : 'резерв'} под ${x.order}`).join('');
  return `<figure class="scheme" style="inline-size:${Math.max(w, 140)}px">${s}<figcaption id="cap-${suffix}">` +
    `<b>${esc(r.id)}</b> · ${sz(r.size)}<br><span class="muted">${esc(r.place)}${r.defect ? ' · с дефектом' : ''}${res}</span>` +
    `<span class="sr">. На остатке: ${esc(contents)}</span></figcaption></figure>`;
}

// Одна шкала сохраняется при переключении плана.
function setScale(groups) {
  const width = $('#choice').clientWidth;
  const available = (width > 790 ? width * .66 : width) * .95;
  const sizes = groups.filter(group => group.length);
  const longest = Math.max(...sizes.map(group => group.reduce((sum, remnant) => sum + remnant.size[0], 0)));
  const highest = Math.max(...sizes.flat().map(remnant => remnant.size[1]));
  SCALE = Math.min(Math.max(available - 16, 110) / longest, schemeH() / highest, 0.32);
}

const scaleOne = r => (SCALE = Math.min(0.32, schemeH() / r.size[1], 500 / r.size[0]));

export async function runCompare(part, A, B, seed, timeLimit) {
  const el = $('#choice');
  const request = ++compareRequest, card = st.card;
  $('#action').hidden = true;
  el.setAttribute('aria-busy', 'true');
  el.innerHTML = `<h2 id="choiceTitle">Цена выбора</h2><p class="muted" style="margin-block-start:var(--s2)">Строю два плана раскроя и проверяю их validate.py…</p>`;
  let result;
  try { result = await api.compare(part, A, B, seed, timeLimit); }
  catch (e) { result = { status: 'unavailable', reason: e.message, part, A, B }; }
  if (request !== compareRequest || st.card !== card) return;
  st.sel = null;
  st.cmp = { ...result, seed };
  st.view = 'compare';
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
  const detailsOpen = $('#comparisonDetails')?.open;
  el.setAttribute('aria-busy', 'false');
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

  const changed = new Set(cmp.affected.map(row => row.part));
  const other = variant => variant === 'A' ? 'B' : 'A';
  if (!st.sel) st.sel = cmp.better || (f.baseline?.id === cmp.B ? 'B' : 'A');
  const selected = st.sel;
  const variants = cmp.better === 'B' ? ['B', 'A'] : ['A', 'B'];
  const remnants = variant => Object.values(cmp.views[variant])
    .filter(remnant => remnant.id === cmp[variant] || remnant.parts.some(part => changed.has(part.part)));
  setScale(variants.map(remnants));

  const amount = Math.abs(cmp.delta_tg);
  const delta = selected === cmp.better ? '+' : '−';
  const title = cmp.status === 'same' ? 'Оба варианта равноценны'
    : selected === cmp.better ? `Рекомендуем ${esc(cmp[selected])}` : `Вариант ${esc(cmp[selected])}`;
  const compareTo = cmp.status === 'same' ? 'Разница между планами'
    : `стоимости замещённого стекла к плану ${esc(cmp[other(selected)])}`;
  const consequences = cmp.affected.filter(row => row.part !== cmp.part);
  const location = row => row['in_' + selected] === 'NEW'
    ? '<span class="to-new">На новый лист</span>'
    : `<span>Со склада · ${esc(row['in_' + selected])}</span>`;
  const effects = consequences.length
    ? `<ul class="plan-effects">${consequences.map(row =>
      `<li><div><b>${esc(row.order)}</b><span class="cap">${esc(row.part)}</span></div>${location(row)}</li>`).join('')}</ul>`
    : '<p class="muted">Другие детали остаются на своих местах.</p>';
  const picker = `<div class="switch" role="group" aria-label="План раскроя">${variants.map(variant =>
    `<button type="button" data-v="${variant}" aria-pressed="${variant === selected}">${esc(cmp[variant])}</button>`).join('')}</div>`;
  const proof = variants.map(variant => {
    const v = cmp.validation[variant];
    return `<li>${esc(cmp[variant])}: проверка validate.py, ошибок ${v.errors}, пропусков ${v.missing}, покрытие всего набора ${pct(v.coverage)}.</li>`;
  });
  const area = Math.abs(cmp.area_B_m2 - cmp.area_A_m2);
  if (area) proof.push(`<li>Разница: ${fm2(area, 4)} м² × ${fmt(amount / area)} ₸/м² по materials.csv = ${fmt(amount)} ₸ стоимости материала.</li>`);
  el.innerHTML = `<div class="hero${amount ? '' : ' neutral'}">
    <div><p class="eyebrow">Цена выбора</p><h2 id="choiceTitle">${title}</h2></div>
    <div class="sum"><span class="money">${amount ? delta : ''}${fmt(amount)}${NBSP}₸</span>
      <span class="money-note">${compareTo}</span></div>
  </div>
  <div class="scenario-nav">${picker}<span class="cap">План раскроя</span></div>
  <div class="current-plan">
    <div class="schemes">${remnants(selected).map(remnant =>
      scheme(remnant, { focus: cmp.part, changed, id: selected })).join('')}</div>
    <section class="impact" aria-labelledby="impactTitle">
      <h3 id="impactTitle">Что будет с другими заказами</h3>${effects}
    </section>
  </div>
  <details class="more" id="comparisonDetails"${detailsOpen ? ' open' : ''}><summary>Расчёт и проверка</summary>
    <ul class="note">${proof.join('')}${(cmp.proofs || []).map(p => `<li>${esc(p)}</li>`).join('')}</ul>
    <p class="note">Сравниваются два найденных плана. Детали, которые меняют остаток, заштрихованы. Масштаб схем одинаков.</p>
    <div class="compare-head" style="margin-block:var(--s3) 0">${controls()}</div>
  </details>
  <p class="cap" id="cmpMsg" role="status"></p>`;
  el.querySelectorAll('.switch button').forEach(button => {
    button.onclick = () => {
      st.sel = button.dataset.v;
      renderChoice();
      ui.renderAction();
      focusOn(`.switch button[data-v="${st.sel}"]`);
    };
  });
  bindControls();
}
