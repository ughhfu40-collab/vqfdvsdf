// «Вторая жизнь остатка»: предпросмотр того, что останется после резки детали.
// Расчёт — code/second_life.py (/api/second_life). Здесь только отрисовка: склад и итоги не меняются.
import { $, NBSP, pct, esc } from './format.js';
import * as api from './api.js';
import { st } from './state.js';

const cache = new Map(); // part → ответ сервера

// Схема одного порядка реза: остаток, деталь, линии резов, куски; лучший кусок — с деталью-кандидатом.
function cutScheme(r, v, scale, id) {
  const [W, H] = r.remnant.size, [px, py, pw, ph] = r.part_rect, k = 1 / scale;
  const w = Math.round(W * scale), h = Math.round(H * scale), fs = 12.5 * k;
  const b = v.best;
  let s = `<svg width="${w}" height="${h}" viewBox="0 0 ${W} ${H}" aria-hidden="true">`;
  s += `<rect x="0" y="0" width="${W}" height="${H}" fill="var(--glass-2)" stroke="var(--ink-2)" stroke-width="${1.5 * k}"/>`;
  s += `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="var(--part)" stroke="var(--ink)" stroke-width="${k}"/>`;
  if (pw > fs * 5 && ph > fs * 1.6) s += `<text x="${px + pw / 2}" y="${py + ph / 2 + fs * 0.35}" text-anchor="middle" fill="var(--ink)" style="font-size:${fs}px;font-weight:600">${esc(r.part)}</text>`;
  v.pieces.forEach((pc, i) => {
    const [x, y, pw2, ph2] = pc.rect, isBest = b && b.piece === i;
    s += `<rect x="${x}" y="${y}" width="${pw2}" height="${ph2}" fill="${isBest ? 'var(--accent-tint)' : 'none'}" stroke="${isBest ? 'var(--accent)' : 'var(--ink-2)'}" stroke-width="${(isBest ? 2 : 1) * k}" stroke-dasharray="${5 * k} ${3 * k}"/>`;
    if (isBest) {
      const [cw, ch] = b.placed;
      s += `<rect x="${x + 5}" y="${y + 5}" width="${cw}" height="${ch}" fill="var(--accent)" fill-opacity=".85"/>`;
      if (cw > fs * 4.2 && ch > fs * 1.6) s += `<text x="${x + 5 + cw / 2}" y="${y + 5 + ch / 2 + fs * 0.35}" text-anchor="middle" fill="#fff" style="font-size:${fs}px;font-weight:600">${esc(b.part)}</text>`;
      else s += `<text transform="translate(${x + 5 + cw / 2} ${y + 5 + ch / 2}) rotate(-90)" text-anchor="middle" dy="${fs * 0.35}" fill="#fff" style="font-size:${fs}px;font-weight:600">${esc(b.part)}</text>`;
    }
  });
  for (const [x0, y0, x1, y1] of v.cuts) s += `<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}" stroke="var(--ink)" stroke-width="${1.5 * k}"/>`;
  return s + '</svg>';
}

const dims = a => `${a[0]}×${a[1]}`;

function variantText(r, v) {
  const list = v.pieces.map(pc => `${dims(pc.size)}${NBSP}мм <span class="cap">(полезно ${dims(pc.useful)})</span>`).join(', ');
  const b = v.best;
  let out;
  if (!b) out = `<p>Деталям из очереди эти куски не подходят.</p>`;
  else {
    const what = `${esc(b.part)} из ${esc(b.order)}, ${dims(b.size)}${NBSP}мм${b.rot ? ', с поворотом' : ''}`;
    out = b.kind === 'save'
      ? `<p>Встаёт ${what}. Тогда <b>${esc(b.saved)}</b> (${dims(b.saved_size)}, ${esc(b.saved_place)}) остаётся целым.</p>`
      : `<p>Встаёт ${what} — сейчас она на новом листе.</p>`;
  }
  return `<p class="cap">${list ? 'Куски: ' + list : 'Пригодных кусков нет — после обрези остаётся отход.'}</p>${out}`;
}

function body(r) {
  if (r.status !== 'ok') {
    return `<p>${esc(r.reason)}</p><p class="cap">Работаем с обычным проверенным планом.</p>`;
  }
  const [W, H] = r.remnant.size;
  const pw = $('#plan')?.clientWidth || 600;
  const avail = Math.max(pw < 560 ? pw - 40 : pw / 2 - 28, 130); // на узком экране варианты друг под другом
  const scale = Math.min(avail / W, 150 / H, 0.3);
  const best = r.variants.find(v => v.key === r.better);
  const verdictOf = v => !v.best ? '<span class="lv-no">ничего не даёт</span>'
    : v.best.kind === 'save' ? `<span class="lv-yes">сохраняет ${esc(v.best.saved)}</span>` : `<span class="lv-yes">закрывает ${esc(v.best.part)}</span>`;
  const cols = r.variants.map(v => `<div class="life-var${r.better === v.key ? ' is-better' : ''}"><h4>${esc(v.title)} ${verdictOf(v)}</h4>
      ${cutScheme(r, v, scale, v.key)}${variantText(r, v)}</div>`).join('');
  const b = best?.best || r.variants.find(v => v.best)?.best;
  const tight = b
    ? (Math.min(...b.slack) === 0
      ? `<div class="life-warn"><b>Посадка ровно в размер — сначала обмер</b>
          <span class="edge"><span class="edge-ok">${b.min_side}${NBSP}мм — ${esc(b.part)} входит</span><span class="edge-no">${b.fails_at}${NBSP}мм — уже не входит</span></span></div>`
      : `<p class="cap">Запас по самой узкой стороне — ${Math.min(...b.slack)}${NBSP}мм.</p>`)
    : '';
  const val = b?.validate
    ? `<li>validate.py на модели, где этот кусок добавлен как остаток и ${esc(b.part)} перенесена на него: ошибок ${b.validate.errors}, пропусков ${b.validate.missing}, покрытие ${pct(b.validate.coverage)}. Это проверка геометрии, а не живой резки.</li>`
    : '';
  const verdict = r.equal ? '<p class="cap">Оба порядка реза дают одинаковый результат — ни один не лучше.</p>' : '';
  // Сверка с планом сравнения на экране: если решатель там уже ставит ту же деталь на этот остаток — говорим об этом.
  const shown = st.view === 'compare' && st.cmp?.views?.[st.sel]?.[r.remnant.id];
  const same = b && shown && shown.parts.some(p => p.part === b.part)
    ? `<p class="cap">В плане сравнения выше решатель тоже ставит ${esc(b.part)} на ${esc(r.remnant.id)} рядом с ${esc(r.part)} — это тот же кусок.</p>` : '';
  return `<p class="preview-tag">Предпросмотр · склад не меняется</p><p class="life-head">${esc(r.headline)}</p>
    <p class="cap">По проверенному плану ${esc(r.part)} ${dims(r.size)}${NBSP}мм режется одна из ${esc(r.remnant.id)} ${dims(r.remnant.size)}${NBSP}мм (${esc(r.remnant.place)}). Обрезь ${r.trim}${NBSP}мм по краям, рез ${r.kerf}${NBSP}мм; у нового куска снова обрезь ${r.trim}${NBSP}мм.</p>
    ${verdict}<div class="life-vars">${cols}</div>${tight}${same}
    <ul class="note">${val}<li>Предпросмотр: склад, резервы, план и итоги не меняются. После резки обмерьте кусок и внесите его во вкладке «Склад».</li></ul>`;
}

export function lifeBlock() {
  return `<details class="more life" id="lifeDetails"${st.lifeOpen ? ' open' : ''}><summary>Вторая жизнь остатка</summary><div id="lifeBody"></div></details>`;
}

async function fill() {
  const part = st.focus, el = $('#lifeBody');
  if (!el) return;
  if (!cache.has(part)) {
    el.innerHTML = '<p class="cap">Считаю, что останется после резки…</p>';
    try { cache.set(part, await api.secondLife(part)); }
    catch (e) { el.innerHTML = `<p>Не удалось посчитать: ${esc(e.message)}. Работаем с обычным планом.</p>`; return; }
  }
  if (st.focus === part && $('#lifeBody')) $('#lifeBody').innerHTML = body(cache.get(part));
  // Пришли по ссылке «что останется после резки»: один раз показываем раскрытие, а не верх «Цены выбора».
  if (st.lifeScroll) {
    st.lifeScroll = false;
    const sm = $('#lifeDetails summary');
    sm.focus({ preventScroll: true });
    $('#lifeDetails').scrollIntoView({ block: 'start' });
  }
}

export function bindLife() {
  const det = $('#lifeDetails');
  if (!det) return;
  det.addEventListener('toggle', () => { st.lifeOpen = det.open; if (det.open) fill(); });
  if (det.open) fill();
}

export const clearLife = () => cache.clear();
