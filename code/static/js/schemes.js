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

// Размерные линии остатка: длина сверху, ширина слева — тот же вид, что на схеме главной.
function dims(W, H, k) {
  const y = -9 * k, x = -9 * k, t = 3.5 * k, fs = 10.5 * k;
  return `<g class="dim" stroke="var(--ink-3)" stroke-width="${k}">` +
    `<line x1="0" y1="${y}" x2="${W}" y2="${y}"/><line x1="0" y1="${y - t}" x2="0" y2="${y + t}"/><line x1="${W}" y1="${y - t}" x2="${W}" y2="${y + t}"/>` +
    `<line x1="${x}" y1="0" x2="${x}" y2="${H}"/><line x1="${x - t}" y1="0" x2="${x + t}" y2="0"/><line x1="${x - t}" y1="${H}" x2="${x + t}" y2="${H}"/></g>` +
    `<text x="${W / 2}" y="${y - 3 * k}" text-anchor="middle" fill="var(--ink-2)" style="font-size:${fs}px;font-variant-numeric:tabular-nums">${W}</text>` +
    `<text transform="translate(${x - 3 * k} ${H / 2}) rotate(-90)" text-anchor="middle" fill="var(--ink-2)" style="font-size:${fs}px">${H}</text>`;
}

// Схема одного остатка: контур, обрезь 5 мм пунктиром, детали по координатам из движка.
// o.place=false — не повторять место хранения (оно уже написано рядом с кнопкой).
export function scheme(r, o = {}) {
  const [W, H] = r.size, w = Math.round(W * SCALE), h = Math.round(H * SCALE), k = 1 / SCALE;
  const suffix = `${o.id}-${encodeURIComponent(r.id)}`;
  const pid = `h-${suffix}`;
  // Общий язык схем (как на главной): размерные линии сверху и слева, стекло остатка — светлая штриховка
  const PX = 24, pad = PX * k, gid = `g-${suffix}`;
  let s = `<svg width="${w + PX}" height="${h + PX}" viewBox="${-pad} ${-pad} ${W + pad} ${H + pad}" role="img" aria-labelledby="cap-${suffix}">${hatch(k, pid)}`;
  s += `<defs><pattern id="${gid}" width="${12 * k}" height="${12 * k}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
       `<rect width="${12 * k}" height="${12 * k}" fill="var(--glass-2)"/><line x1="0" y1="0" x2="0" y2="${12 * k}" stroke="#ffffff" stroke-opacity=".7" stroke-width="${2 * k}"/></pattern></defs>`;
  s += dims(W, H, k);
  s += `<rect x="0" y="0" width="${W}" height="${H}" fill="url(#${gid})" stroke="var(--ink-2)" stroke-width="${1.5 * k}"/>`;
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
  return `<figure class="scheme" style="inline-size:${Math.max(w + PX, 120)}px">${s}<figcaption id="cap-${suffix}">` +
    `<b>${esc(r.id)}</b> <span class="muted">${r.size[0]}×${r.size[1]}</span>${place}${r.defect ? ' · с дефектом' : ''}${res}` +
    `<span class="sr">. На остатке: ${esc(contents)}</span></figcaption></figure>`;
}

// Ширина колонки схемы: на широком экране — левая колонка, на узком — вся ширина.
function planWidth() {
  const el = $('#plan'), w = el.clientWidth || $('#workspace').clientWidth;
  const cs = getComputedStyle(el), pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
  return Math.max(w - pad - 2 * 16 - 8, 180); // минус отступы колонки и подложки схем
}

// Одна шкала для обоих вариантов: при переключении размеры стекла не прыгают.
function setScale(groups) {
  const gap = 16, avail = planWidth();
  const sizes = groups.filter(g => g.length);
  const longest = Math.max(...sizes.map(g => g.reduce((s, r) => s + r.size[0], 0)));
  const widest = Math.max(...sizes.map(g => g.length));
  const highest = Math.max(...sizes.flat().map(r => r.size[1]));
  SCALE = Math.min((avail - (widest - 1) * gap - widest * 24) / longest, schemeH() / highest, 0.34);  // 24 px — размерные линии
}

const scaleOne = r => (SCALE = Math.min(0.34, schemeH() / r.size[1], (planWidth() - 32) / r.size[0]));

function loading(text) {
  $('#choice').innerHTML = `<p class="eyebrow">Цена выбора</p><h2 id="choiceTitle">${text}</h2>`;
  $('#plan').innerHTML = '';
  $('#workspace').classList.remove('no-plan');
}

// Сравнение считается на сервере (при первом открытии — десятки секунд). Пока оно идёт, заказ уже показан по
// текущему проверенному плану, а поиск и разделы работают. Один и тот же расчёт не запрашивается дважды;
// ответ для другого заказа (O002 → O023) не перерисовывает экран.
const inflight = new Map();   // ключ → Promise ответа сервера
let tick = null;
export const clearCompareCache = () => inflight.clear();

export async function runCompare(part, A, B, seed, timeLimit) {
  const el = $('#choice');
  const request = ++compareRequest, card = st.card;
  const key = [card.version, part, A, B, seed, timeLimit || ''].join('|');
  st.view = 'pending';
  st.pending = { A, B, t0: performance.now() };
  st.cmp = null;
  st.sel = null;
  el.setAttribute('aria-busy', 'true');
  renderChoice(); ui.renderAction();
  clearInterval(tick);
  tick = setInterval(() => {
    const t = $('#cmpElapsed');
    if (!t || st.view !== 'pending') return clearInterval(tick);
    t.textContent = Math.round((performance.now() - st.pending.t0) / 1000) + ' с';
  }, 1000);
  // Расчёты для других деталей больше не нужны — освобождаем процессор для этого заказа
  for (const k of [...inflight.keys()]) if (k.split('|')[1] !== part) inflight.delete(k);
  api.cancelCompares(part);
  if (!inflight.has(key)) {
    inflight.set(key, api.compare(part, A, B, seed, timeLimit)
      .catch(e => ({ status: 'unavailable', reason: e.message, part, A, B, failed: true })));
  }
  let result = await inflight.get(key);
  if (result.status === 'unavailable' || result.stale || result.failed || result.cancelled) inflight.delete(key);  // повтор посчитает заново
  if (request !== compareRequest || st.card !== card) return;   // уже открыт другой заказ или другое сравнение
  clearInterval(tick);
  if (result.stale) {
    result = { status: 'unavailable', part, A, B, reason: 'Пока шёл расчёт, план изменился (резерв, списание или загрузка файлов). Этот результат не используется.' };
  }
  st.sel = null;
  st.cmp = { ...result, seed, retry: { part, A, B, seed, timeLimit } };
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
      ? `${esc(othId)} остаётся для ${esc(pr.order)}: ${esc(pr.part)} подходит только к нему. Этот план замещает нового стекла на ${fmt(Math.abs(cmp.delta_tg))}${NBSP}₸ больше.`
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
    el.innerHTML = `<p class="eyebrow">Цена выбора</p><h2 id="choiceTitle">Режем из нового листа</h2>
      <p class="why">Подходящих остатков на складе нет: деталь ${esc(f.part)} режем из нового листа 3210${NBSP}×${NBSP}2250${NBSP}мм. Сравнивать нечего.</p>`;
    plan.innerHTML = '';
    return;
  }
  if (st.view === 'pending') {
    const r = f.baseline || f.candidates[0], { A, B } = st.pending;
    el.innerHTML = `<p class="eyebrow">Цена выбора</p><h2 id="choiceTitle">${r ? `По текущему плану: ${esc(r.id)}` : 'Режем из нового листа'}</h2>
      <p class="pending" role="status"><span class="spin" aria-hidden="true"></span>Сравниваем остатки ${esc(A)} и ${esc(B)}… <span id="cmpElapsed">0 с</span></p>
      <p class="why">${r ? `Сейчас деталь ${esc(f.part)} стоит в проверенном плане на ${esc(r.id)}${r.place ? ` (${esc(r.place)})` : ''}. ` : ''}Рекомендация и разница по материалу появятся, когда оба плана пройдут validate.py. Поиск и другие разделы работают.</p>`;
    if (r) {
      scaleOne(r);
      plan.innerHTML = `<p class="plan-title">Текущий проверенный план</p><div class="schemes">${scheme(r, { focus: f.part, id: 'base', place: false })}</div>`;
    } else { plan.innerHTML = ''; ws.classList.add('no-plan'); }
    return;
  }
  if (st.view === 'one') {
    const r = f.baseline || f.candidates[0];
    el.innerHTML = `<p class="eyebrow">Цена выбора</p><h2 id="choiceTitle">Берём ${esc(r.id)}</h2>
      <p class="why">Деталь ${esc(f.part)} помещается только в остаток ${esc(r.id)} — сравнивать не с чем.</p>`;
    scaleOne(r);
    plan.innerHTML = `<div class="schemes">${scheme(r, { focus: f.part, id: 'one', place: false })}</div>${lifeBlock()}`;
    bindLife();
    return;
  }
  if (cmp.status === 'unavailable') {
    const b = f.baseline;
    el.innerHTML = `<p class="eyebrow">Цена выбора</p><h2 id="choiceTitle">Сравнить не удалось</h2>
      <div class="notice" role="alert"><p>${esc(cmp.reason)}</p>
      <p>Действует ранее проверенный план: ${pct(S.plan_check.coverage)} площади со склада, ошибок ${S.plan_check.errors}. Резерв — только по нему.</p>
      ${cmp.retry ? '<button class="btn-2" id="retryCmp">Повторить сравнение</button>' : ''}</div>`;
    if (b) scaleOne(b);
    plan.innerHTML = `${b ? `<p class="plan-title">Остаток по проверенному плану</p><div class="schemes">${scheme(b, { focus: f.part, id: 'base', place: false })}</div>` : ''}
      ${lifeBlock()}
      <details class="more" id="checkDetails"${checkOpen ? ' open' : ''}><summary>Проверка раскроя</summary>
        <p class="note">Выберите другую пару остатков и сравните ещё раз.</p>
        <div class="compare-head">${controls()}</div><p class="cap" id="cmpMsg" role="status"></p></details>`;
    bindControls();
    bindLife();
    const rb = $('#retryCmp');
    if (rb) rb.onclick = () => { const x = cmp.retry; ui.refreshOrder().then(() => ui.runCompare(x.part, x.A, x.B, x.seed)); };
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
    : isRec ? `нового стекла замещается больше, чем при выборе ${esc(vs)} (не прибыль)`
      : `нового стекла замещается меньше, чем при выборе ${esc(vs)}`;
  const sw = `<div class="switch" role="group" aria-label="План раскроя">${variants.map(v =>
    `<button type="button" data-v="${v}" aria-pressed="${v === sel}"><span class="sw-id">${esc(cmp[v])}</span>${v === rec ? '<span class="rec">рекомендуем</span>' : ''}</button>`).join('')}</div>`;

  el.innerHTML = `<p class="eyebrow">Цена выбора</p>
    <h2 id="choiceTitle">${title}</h2>
    ${sw}
    <p class="why">${reason(cmp, sel)}</p>
    <div class="delta${!isRec ? ' neutral' : ''}"><span class="delta-label">Разница в стоимости замещённого стекла</span><span class="money">${sign}${fmt(amount)}${NBSP}₸</span><span class="money-note">${note}</span></div>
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
