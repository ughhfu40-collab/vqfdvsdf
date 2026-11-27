// Действия менеджера: выбрать остаток (резерв), списать, снять резерв; цена клиенту; ответ и напоминание.
import { $, NBSP, fmt, fm2, esc, focusOn } from './format.js';
import * as api from './api.js';
import { st, ui, cur } from './state.js';

// Какой остаток предлагать основной кнопкой: рекомендованный вариант сравнения или остаток проверенного плана.
function target() {
  const f = cur(), { cmp } = st;
  if (st.view === 'compare' && cmp.status !== 'unavailable') {
    const t = cmp.better || 'A', o = t === 'A' ? 'B' : 'A';
    return { rid: cmp[t], csv: cmp.validation[t].csv, alt: cmp[o], altCsv: cmp.validation[o].csv };
  }
  if (f.baseline) return { rid: f.baseline.id, csv: null };
  if (f.candidates.length) return { rid: f.candidates[0].id, csv: null };
  return null;
}

async function reload() {
  st.S = await api.getState();
  st.card = await api.getOrder(st.card.order, st.focus);
  ui.refreshPlanState(); ui.renderOrder(); renderAction(); renderAfter();
}

function priceBlock(f) {
  const q = f.quote, k = q.ksm;
  const price = q.status === 'ok'
    ? `<span class="money">${fmt(q.price)}${NBSP}₸</span>`
    : `<span><b>Уточнит менеджер.</b> ${esc(q.note)}</span>`;
  const client = q.status === 'ok'
    ? `<dl>
      <dt>Позиция каталога</dt><dd>«${esc(q.item.название)}» <code>${q.item.id}</code></dd>
      <dt>Единица</dt><dd>${q.unit.replace('тг', '₸')}</dd>
      <dt>Тариф</dt><dd>${fmt(q.tariff)}${NBSP}₸ за м²${q.item.цена_листа_тг ? ` (цена целого листа ${fmt(q.item.цена_листа_тг)}${NBSP}₸ здесь не применяется)` : ''}</dd>
      <dt>Формула</dt><dd>${f.size[0]}${NBSP}×${NBSP}${f.size[1]}${NBSP}мм ÷ 1${NBSP}000${NBSP}000 = ${fm2(q.area_m2)}${NBSP}м² × ${fmt(q.tariff)}${NBSP}₸ = <b>${fmt(q.price)}${NBSP}₸</b></dd>
      <dt>Источник</dt><dd>ksm_knowledge_base.json, прайс KSM от 27.10.2026. Окончательную цену подтверждает менеджер.</dd></dl>`
    : `<p style="margin-block-start:var(--s2)">${esc(q.note)}</p><p class="cap" style="margin-block-start:var(--s1)">${esc(q.rule)}</p>`;
  return `<div><div class="price"><h2>Предварительная цена клиенту</h2>${price}</div>
  <details><summary>Откуда взялась цена?</summary><div class="calc">
    <div><h3>Цена клиенту — по каталогу KSM</h3>${client}</div>
    <div><h3>Стоимость замещённого материала — для KSM</h3><dl>
      <dt>Тариф</dt><dd>${fmt(k.tariff)}${NBSP}₸ за м², цена нового стекла</dd>
      <dt>Формула</dt><dd>${fm2(k.area_m2)}${NBSP}м² × ${fmt(k.tariff)}${NBSP}₸ = <b>${fmt(k.cost)}${NBSP}₸</b></dd>
      <dt>Источник</dt><dd>materials.csv</dd></dl>
      <p class="cap" style="margin-block-start:var(--s2)">Столько нового стекла не придётся резать, если деталь закрыта остатком. Это не цена для клиента и не прибыль.</p></div>
  </div></details></div>`;
}

export function renderAction() {
  const f = cur(), res = f.reservation, tgt = target();
  let main;
  if (res) {
    main = res.status === 'used'
      ? `<p class="ok-line">Остаток ${res.remnant} списан под заказ ${res.order}</p><p class="cap">${esc(res.used_at || '')}</p>`
      : `<p class="ok-line">Остаток ${res.remnant} зарезервирован под заказ ${res.order}</p>
        <p class="cap">${esc(res.at)}. Остаток убран из продажи и из предложений для других заказов.</p>
        <div class="reserved"><button class="btn-2" id="useBtn">Списать ${res.remnant} после раскроя</button><button class="linkbtn" id="unBtn">Снять резерв</button></div>`;
  } else if (tgt) {
    main = `${st.reco}<div class="btn-row"><button class="btn" id="pickBtn">Выбрать остаток ${tgt.rid}</button>
      ${tgt.alt ? `<button class="linkbtn" id="pickAlt">Выбрать ${tgt.alt}</button>` : ''}</div>
      <p class="cap">Остаток резервируется под заказ ${st.card.order}; списание — отдельной кнопкой.</p>`;
  } else {
    main = `<p>Остатка нет — режем из нового листа.</p>`;
  }
  $('#action').innerHTML = `<div class="act-main">${main}<p class="cap" id="actMsg" role="status"></p></div>${priceBlock(f)}`;

  const pick = async (rid, csv, btn) => {
    btn.disabled = true;
    $('#actMsg').textContent = 'Резервирую…';
    try {
      await api.reserve(st.focus, rid, csv);
      await reload();
      focusOn('#afterTitle');
    } catch (e) {
      btn.disabled = false;
      $('#actMsg').textContent = `Не удалось зарезервировать: ${e.message}. Выберите другой остаток.`;
    }
  };
  const on = (id, fn) => { const b = $(id); if (b) b.onclick = () => fn(b); };
  on('#pickBtn', b => pick(tgt.rid, tgt.csv, b));
  on('#pickAlt', b => pick(tgt.alt, tgt.altCsv, b));
  on('#useBtn', async () => {
    if (!confirm(`Списать остаток ${res.remnant} под заказ ${res.order}? Вернуть его на склад будет нельзя.`)) return;
    await api.useRemnant(st.focus);
    await reload();
    focusOn('.ok-line');
  });
  on('#unBtn', async () => { await api.unreserve(st.focus); await reload(); focusOn('#pickBtn'); });
}

export function renderAfter() {
  const f = cur(), el = $('#after'), r = st.card.reminder, { card } = st;
  if (!f.reservation) { el.hidden = true; return; }
  el.hidden = false;
  const c = r && r.clients[0];
  const offer = card.offer
    ? `предложите остаток ${card.offer.remnant_id} — ${esc(card.offer.title.replace('Остаток: ', ''))}, ${fmt(card.offer.price_tg)}${NBSP}₸.`
    : `напомните о стекле «${esc(r.group)}».`;
  el.innerHTML = `<div><h2 id="afterTitle">Ответ клиенту</h2><p class="answer">${esc(card.client_answer)}</p>
    <button class="btn-2" id="copyBtn">Скопировать ответ</button> <span class="cap" id="copyMsg" role="status"></span></div>
  <div><h2>Напоминание</h2>${c
    ? `<p style="margin-block-start:var(--s2)">Напишите клиенту <b>${c.client}</b> (${esc(c.type)}, ведёт ${c.manager}): ${offer}</p>
    <p class="cap" style="margin-block-start:var(--s2)">Почему он: последняя заявка ${c.app} в группе «${esc(r.group)}», как и деталь ${f.part}; модель оценивает возврат в течение 60 дней в ${Math.round(c.score * 100)}${NBSP}%. Главное: ${c.reasons.map(esc).join(', ')}.</p>`
    : '<p class="muted" style="margin-block-start:var(--s2)">В истории заявок нет клиентов этой группы товаров.</p>'}</div>`;
  $('#copyBtn').onclick = async () => {
    try { await navigator.clipboard.writeText(card.client_answer); $('#copyMsg').textContent = 'Скопировано'; }
    catch { $('#copyMsg').textContent = 'Выделите текст и скопируйте вручную'; }
  };
}
