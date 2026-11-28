// «Цена выбора»: блок решения (что взять, почему, что будет с очередью) и схема текущего плана.
// Все числа, причины и раскладки — из ответа движка /api/compare; здесь только отрисовка.
import { $, NBSP, fmt, fm2, pct, sz, esc, focusOn } from './format.js';
import * as api from './api.js';
import { st, ui, cur } from './state.js';
import { lifeBlock, bindLife } from './life.js';

let compareRequest = 0;
let SCALE = 0.2; // px на мм — одна шкала для обоих вариантов

// Высота схем под окно: на ноутбуке решение, схема и кнопка видны без прокрутки.
const schemeH = () => (innerHeight <= 820 ? 230 : innerHeight <= 940 ? 270 : 320);

export function hatch(k = 1, id = 'h') {
  const a = 7 * k, w = 2 * k;
  return `<defs><pattern id="${id}" width="${a}" height="${a}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
    `<rect width="${a}" height="${a}" fill="#eef2f4"/><line x1="0" y1="0" x2="0" y2="${a}" stroke="#6b7280" stroke-width="${w}"/></pattern></defs>`;
}

// Схема одного остатка: контур, обрезь 5 мм пунктиром, детали по координатам из движка.
// o.place=false — не повторять место хранения (оно уже написано рядом с кнопкой).
export function scheme(r, o = {}) {
  const [W, H] = r.size, w = Math.round(W * SCALE), h = Math.round(H * SCALE), k = 1 / SCALE;
  const suffix = `${o.id}-${encodeURIComponent(r.id)}`;
  const pid = `h-${suffix}`;
  let s = `<svg width="${w}" height="${h}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="cap-${suffix}">${hatch(k, pid)}`;
  s += `<rect x="0" y="0" width="${W}" height="${H}" fill="var(--glass-2)" stroke="var(--ink-2)" stroke-width="${1.5 * k}"/>`;
  s += `<rect x="5" y="5" width="${W - 10}" height="${H - 10}" fill="none" stroke="var(--ink-2)" stroke-dasharray="${4 * k} ${3 * k}" stroke-width="${k}"/>`;
  for (const p of r.parts) {
    const [pw, ph] = p.size, pw2 = p.rot ? ph : pw, ph2 = p.rot ? pw : ph;
    const isFocus = p.part === o.focus, isMoved = o.changed && o.changed.has(p.part) && !isFocus;
    const fill = isFocus ? 'var(--accent)' : isMoved ? `url(#${pid})` : 'var(--part)';
    s += `<rect x="${p.x}" y="${p.y}" width="${pw2}" height="${ph2}" fill="${fill}" stroke="var(--ink)" stroke-width="${(isMoved ? 2 : 1) * k}"/>`;
    const fs = 14 * k, fits1 = pw2 > fs * 4.6 && ph2 > fs * 1.6, fits2 = ph2 > fs * 3.2 && pw2 > fs * 6;
    if (!fits1) {
      // узкая высокая деталь: подпись вертикально, чтобы на схеме не было безымянных деталей
      if (ph2 > fs * 4.6 && pw2 > fs * 1.5) {
        const col = isFocus ? '#fff' : 'var(--ink)';
        if (isMoved) s += `<rect x="${p.x + pw2 / 2 - fs * 0.8}" y="${p.y + ph2 / 2 - fs * 2.6}" width="${fs * 1.6}" height="${fs * 5.2}" rx="${3 * k}" fill="var(--surface)"/>`;
        s += `<text transform="translate(${p.x + pw2 / 2} ${p.y + ph2 / 2}) rotate(-90)" text-anchor="middle" dy="${fs * 0.35}" fill="${col}" style="font-size:${fs}px;font-weight:650">${esc(p.part)}</text>`;
      }
      continue;
    }
    const col = isFocus ? '#fff' : 'var(--ink)', cx = p.x + pw2 / 2, cy = p.y + ph2 / 2;
    if (isMoved) s += `<rect x="${cx - fs * 3.2}" y="${cy - (fits2 ? fs * 1.4 : fs * 0.8)}" width="${fs * 6.4}" height="${fits2 ? fs * 2.8 : fs * 1.6}" rx="${3 * k}" fill="var(--surface)"/>`;
    s += `<text x="${cx}" y="${fits2 ? cy - fs * 0.2 : cy + fs * 0.35}" text-anchor="middle" fill="${col}" style="font-size:${fs}px;font-weight:650">${esc(p.part)}</text>`;
    if (fits2) s += `<text x="${cx}" y="${cy + fs * 1.05}" text-anchor="middle" fill="${col}" style="font-size:${fs}px">${pw}×${ph}</text>`;
  }
  s += '</svg>';
  const contents = r.parts.map(p => `${p.part} (${p.order}) ${p.size[0]}×${p.size[1]}`).join(', ') || 'пусто';
  const res = (r.reserved || []).map(x => ` · ${x.status === 'used' ? 'списан' : 'резерв'} под ${x.order}`).join('');
  const place = o.place === false ? '' : ` · <span class="muted">${esc(r.place)}</span>`;
  return `<figure class="scheme" style="inline-size:${Math.max(w, 120)}px">${s}<figcaption id="cap-${suffix}">` +
    `<b>${esc(r.id)}</b> <span class="muted">${r.size[0]}×${r.size[1]}</span>${place}${r.defect ? ' · с дефектом' : ''}${res}` +
    `<span class="sr">. На остатке: ${esc(contents)}</span></figcaption></figure>`;
}

// Ширина колонки схемы: на широком экране — левая колонка, на узком — вся ширина.
function planWidth() {
  const w = $('#plan').clientWidth || $('#workspace').clientWidth;
  return Math.max(w - 2 * 16 - 8, 180); // минус внутренние отступы подложки схем
}

// Одна шкала для обоих вариантов: при переключении размеры стекла не прыгают.
function setScale(groups) {
  const gap = 16, avail = planWidth();
  const sizes = groups.filter(g => g.length);
  const longest = Math.max(...sizes.map(g => g.reduce((s, r) => s + r.size[0], 0)));
  const widest = Math.max(...sizes.map(g => g.length));
  const highest = Math.max(...sizes.flat().map(r => r.size[1]));
  SCALE = Math.min((avail - (widest - 1) * gap) / longest, schemeH() / highest, 0.34);
}

const scaleOne = r => (SCALE = Math.min(0.34, schemeH() / r.size[1], (planWidth() - 8) / r.size[0]));

function loading(text) {
  $('#choice').innerHTML = `<p class="eyebrow">Цена выбора · какой остаток взять</p><h2 id="choiceTitle">${text}</h2>`;
  $('#plan').innerHTML = '';
  $('#workspace').classList.remove('no-plan');
}

export async function runCompare(part, A, B, seed, timeLimit) {
  const el = $('#choice');
  const request = ++compareRequest, card = st.card;
  $('#action').hidden = true;
  el.setAttribute('aria-busy', 'true');
  loading('Строю два плана раскроя…');
  el.insertAdjacentHTML('beforeend', '<p class="muted">Проверяю оба плана validate.py.</p>');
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

// Выбор двух остатков для сравнения — внутри «Проверки раскроя».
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

const other = v => (v === 'A' ? 'B' : 'A');

// Причина рекомендации. «Подходит только к» — только если движок это доказал (cmp.only);
// иначе — вывод из сравнения двух найденных планов.
function reason(cmp, sel) {
  const rec = cmp.better, area = Math.abs(cmp.area_B_m2 - cmp.area_A_m2);
  if (!rec) return `Оба найденных плана закрывают со склада одинаковую площадь стекла.`;
  const recId = cmp[rec], othId = cmp[other(rec)];
  const pr = (cmp.only || []).find(o => o.lost_in === other(rec) && o.remnant === othId);
  if (pr) {
    return sel === rec
      ? `${esc(pr.part)} из ${esc(pr.order)} подходит только к ${esc(othId)}. Выбор ${esc(recId)} оставляет ему этот остаток.`
      : `${esc(pr.part)} из ${esc(pr.order)} подходит только к ${esc(othId)} и вместе с ${esc(cmp.part)} в нём не помещается — уйдёт на новый лист.`;
  }
  return sel === rec
    ? `По двум найденным планам с ${esc(recId)} со склада закрывается на ${fm2(area)}${NBSP}м² стекла больше.`
    : `По двум найденным планам с ${esc(othId)} со склада закрывается на ${fm2(area)}${NBSP}м² стекла меньше, чем с ${esc(recId)}.`;
}

// Последствия для очереди: куда идут остальные затронутые детали в выбранном варианте.
function effects(cmp, sel) {
  const rows = cmp.affected.filter(r => r.part !== cmp.part);
  if (!rows.length) return '<p class="muted">Другие заказы не меняются.</p>';
  return `<ul class="plan-effects">${rows.map(r => {
    const to = r['in_' + sel], was = r['in_' + other(sel)];
    const where = to === 'NEW' ? '<span class="to-new">новый лист</span>' : `остаток ${esc(to)}`;
    const ch = to === was ? '' : ` <span class="cap">вместо ${was === 'NEW' ? 'нового листа' : esc(was)}</span>`;
    return `<li><span><b>${esc(r.order)}</b> <span class="cap">${esc(r.part)}</span></span><span>${where}${ch}</span></li>`;
  }).join('')}</ul>`;
}

export function renderChoice() {
  const el = $('#choice'), plan = $('#plan'), ws = $('#workspace'), f = cur(), { cmp, S } = st;
  const checkOpen = $('#checkDetails')?.open;
  el.setAttribute('aria-busy', 'false');
  ws.classList.remove('no-plan');

  if (st.view === 'none') {
    ws.classList.add('no-plan');
    el.innerHTML = `<p class="eyebrow">Цена выбора · какой остаток взять</p><h2 id="choiceTitle">Режем из нового листа</h2>
      <p class="why">Подходящих остатков на складе нет: деталь ${esc(f.part)} режем из нового листа 3210${NBSP}×${NBSP}2250${NBSP}мм. Сравнивать нечего.</p>`;
    plan.innerHTML = '';
    return;
  }
  if (st.view === 'one') {
    const r = f.baseline || f.candidates[0];
    el.innerHTML = `<p class="eyebrow">Цена выбора · какой остаток взять</p><h2 id="choiceTitle">Берём ${esc(r.id)}</h2>
      <p class="why">Деталь ${esc(f.part)} помещается только в остаток ${esc(r.id)} — сравнивать не с чем.</p>`;
    scaleOne(r);
    plan.innerHTML = `<div class="schemes">${scheme(r, { focus: f.part, id: 'one', place: false })}</div>${lifeBlock()}`;
    bindLife();
    return;
  }
  if (cmp.status === 'unavailable') {
    const b = f.baseline;
    el.innerHTML = `<p class="eyebrow">Цена выбора · какой остаток взять</p><h2 id="choiceTitle">Сравнить не удалось</h2>
      <div class="notice" role="alert"><p>${esc(cmp.reason)}</p>
      <p>Действует ранее проверенный план: ${pct(S.plan_check.coverage)} площади со склада, ошибок ${S.plan_check.errors}.</p></div>`;
    if (b) scaleOne(b);
    plan.innerHTML = `${b ? `<p class="plan-title">Остаток по проверенному плану</p><div class="schemes">${scheme(b, { focus: f.part, id: 'base', place: false })}</div>` : ''}
      ${lifeBlock()}
      <details class="more" id="checkDetails"${checkOpen ? ' open' : ''}><summary>Проверка раскроя</summary>
        <p class="note">Выберите другую пару остатков и сравните ещё раз.</p>
        <div class="compare-head">${controls()}</div><p class="cap" id="cmpMsg" role="status"></p></details>`;
    bindControls();
    bindLife();
    return;
  }

  const changed = new Set(cmp.affected.map(r => r.part));
  if (!st.sel) st.sel = cmp.better || (f.baseline?.id === cmp.B ? 'B' : 'A');
  const sel = st.sel, rec = cmp.better;
  const variants = rec === 'B' ? ['B', 'A'] : ['A', 'B'];
  // целевой остаток первым, затем остатки, где меняются другие детали
  const remnants = v => Object.values(cmp.views[v])
    .filter(r => r.id === cmp[v] || r.parts.some(p => changed.has(p.part)))
    .sort((a, b) => (b.id === cmp[v]) - (a.id === cmp[v]));
  setScale(variants.map(remnants));

  const amount = Math.abs(cmp.delta_tg);
  const isRec = rec && sel === rec;
  const title = !rec ? 'Оба варианта равноценны' : isRec ? `Рекомендуем ${esc(cmp[sel])}` : `Вариант ${esc(cmp[sel])}`;
  const sign = !rec || !amount ? '' : isRec ? '+' : '−';
  const vs = cmp[other(sel)];
  const note = !rec ? `разница с ${esc(vs)}`
    : isRec ? `больше замещённого материала, чем при выборе ${esc(vs)}`
      : `меньше замещённого материала, чем при выборе ${esc(vs)}`;
  const sw = `<div class="switch" role="group" aria-label="План раскроя">${variants.map(v =>
    `<button type="button" data-v="${v}" aria-pressed="${v === sel}"><span class="sw-id">${esc(cmp[v])}</span>${v === rec ? '<span class="rec">рекомендуем</span>' : ''}</button>`).join('')}</div>`;

  el.innerHTML = `<p class="eyebrow">Цена выбора · какой остаток взять</p>
    <h2 id="choiceTitle">${title}</h2>
    ${sw}
    <p class="why">${reason(cmp, sel)}</p>
    <div class="delta${!isRec ? ' neutral' : ''}"><span class="delta-label">Разница по материалу для KSM</span><span class="money">${sign}${fmt(amount)}${NBSP}₸</span><span class="money-note">${note}</span></div>
    <section class="impact" aria-labelledby="impactTitle"><h3 id="impactTitle">Что будет с другими заказами</h3>${effects(cmp, sel)}</section>`;

  const proof = variants.map(v => {
    const x = cmp.validation[v];
    return `<li>План с ${esc(cmp[v])}: validate.py — ошибок ${x.errors}, пропусков ${x.missing}, покрытие всего набора ${pct(x.coverage)}.</li>`;
  });
  const area = Math.abs(cmp.area_B_m2 - cmp.area_A_m2);
  if (area) proof.push(`<li>Разница: ${fm2(area, 4)}${NBSP}м² × ${fmt(amount / area)}${NBSP}₸/м² (materials.csv) = ${fmt(amount)}${NBSP}₸ стоимости замещённого материала. Это не цена клиенту и не прибыль.</li>`);
  plan.innerHTML = `<p class="plan-title">Раскрой при выборе ${esc(cmp[sel])} <span class="cap">· масштаб общий для обоих вариантов</span></p>
    <div class="schemes">${remnants(sel).map(r => scheme(r, { focus: cmp.part, changed, id: sel, place: r.id !== cmp[sel] })).join('')}</div>
    ${lifeBlock()}
    <details class="more" id="checkDetails"${checkOpen ? ' open' : ''}><summary>Проверка раскроя</summary>
      <ul class="note">${proof.join('')}${(cmp.proofs || []).map(p => `<li>${esc(p)}</li>`).join('')}</ul>
      <p class="note">Сравниваются два найденных плана; остальные материалы — из базового плана. Заштрихованы детали, которые меняют место между вариантами.</p>
      <div class="compare-head">${controls()}</div><p class="cap" id="cmpMsg" role="status"></p>
    </details>`;

  el.querySelectorAll('.switch button').forEach(b => {
    b.onclick = () => {
      st.sel = b.dataset.v;
      renderChoice();
      ui.renderAction();
      focusOn(`.switch button[data-v="${st.sel}"]`);
    };
  });
  bindControls();
  bindLife();
}
