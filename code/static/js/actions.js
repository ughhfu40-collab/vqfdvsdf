// Действия менеджера: выбрать остаток (резерв), списать, снять резерв; цена клиенту; ответ и напоминание.
import { $, NBSP, fmt, fm2, esc, focusOn } from './format.js';
import * as api from './api.js';
import { st, ui, cur } from './state.js';
import { clearLife } from './life.js';
import { clearCompareCache } from './schemes.js';

// Какой остаток предлагать основной кнопкой: рекомендованный вариант сравнения или остаток проверенного плана.
function target() {
  const f = cur(), { cmp } = st;
  if (st.view === 'pending') return { pending: true };   // пока идёт сравнение, резерв не предлагаем
  if (st.view === 'compare' && cmp.status !== 'unavailable') {
    const t = st.sel || cmp.better || 'A';
    return { rid: cmp[t], csv: cmp.validation[t].csv, version: cmp.version };
  }
  if (f.baseline) return { rid: f.baseline.id, csv: null };
  if (f.candidates.length) return { rid: f.candidates[0].id, csv: null };
  return null;
}

async function reload() {
  clearLife(); // план мог измениться после резерва
  clearCompareCache();
  st.S = await api.getState();
  st.card = await api.getOrder(st.card.order, st.focus);
  ui.refreshPlanState(); ui.renderOrder(); renderAction(); renderAfter();
  // план сменил версию: сравнение запрашиваем заново, чтобы кнопка резерва несла свежую версию
  // (после «снять резерв» сервер отдаёт готовый результат того же состояния сразу)
  const x = st.cmp && st.cmp.retry;
  if (x && x.part === st.focus && !cur().reservation) ui.runCompare(x.part, x.A, x.B, x.seed);
}

// Цена клиенту — отдельной строкой; по клику: позиция каталога, тариф, формула.
// Стоимость замещённого материала для KSM — внутри того же раскрытия, отдельно и с пометкой.
function priceBlock(f) {
  const q = f.quote, k = q.ksm;
  const value = q.status === 'ok' ? `<b class="money">${fmt(q.price)}${NBSP}₸</b>` : '<b>уточнит менеджер</b>';
  const client = q.status === 'ok'
    ? `<dl>
      <dt>Позиция каталога</dt><dd>«${esc(q.item.название)}» <code>${q.item.id}</code></dd>
      <dt>Тариф</dt><dd>${fmt(q.tariff)}${NBSP}₸ за м²${q.item.цена_листа_тг ? ` (цена целого листа ${fmt(q.item.цена_листа_тг)}${NBSP}₸ здесь не применяется)` : ''}</dd>
      <dt>Формула</dt><dd>${f.size[0]}${NBSP}×${NBSP}${f.size[1]}${NBSP}мм = ${fm2(q.area_m2)}${NBSP}м² × ${fmt(q.tariff)}${NBSP}₸ = <b>${fmt(q.price)}${NBSP}₸</b></dd>
      <dt>Источник</dt><dd>${esc(q.source_file || 'ksm_knowledge_base.json')}: ${esc(q.source || '')}. Окончательную цену подтверждает менеджер.</dd></dl>`
    : `<p>${esc(q.note)}</p><p class="cap">${esc(q.rule)}</p>`;
  return `<details class="quote" id="priceDetails"><summary><span class="q-label">Предварительная цена клиенту<small>по каталогу KSM, подтверждает менеджер</small></span> ${value} <span class="how">Как посчитано</span></summary>
    <div class="calc">${client}
    <p class="cap">Не путать с «Ценой выбора»: стоимость замещённого материала для KSM — ${fm2(k.area_m2)}${NBSP}м² × ${fmt(k.tariff)}${NBSP}₸ (materials.csv) = ${fmt(k.cost)}${NBSP}₸. Это не цена клиенту и не прибыль.</p></div></details>`;
}

export function renderAction() {
  const f = cur(), res = f.reservation, tgt = target();
  let main;
  if (res) {
    main = res.status === 'used'
      ? `<p class="ok-line">Остаток ${res.remnant} списан под заказ ${res.order}</p><p class="cap">${esc(res.used_at || '')}</p>`
      : `<p class="ok-line">✓ ${res.remnant} в резерве под заказ ${res.order}</p>
        <p class="cap">${esc(res.at)}. Убран из продажи и из предложений другим заказам. Ответ клиенту и напоминание — ниже.</p>
        <div class="reserved"><button class="btn-2" id="useBtn">Списать ${res.remnant} после раскроя</button></div>`;
  } else if (tgt && tgt.pending) {
    main = `<div class="btn-row"><button class="btn btn-lg" disabled>Зарезервировать</button><span class="cap">Кнопка станет активной после сравнения</span></div>`;
  } else if (tgt) {
    const place = (f.candidates.find(c => c.id === tgt.rid) || {}).place || '';
    main = `<div class="btn-row"><button class="btn btn-lg" id="pickBtn">Зарезервировать ${tgt.rid}</button><span class="place"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 4h16v16H4zM4 10h16M4 16h16"/></svg>${esc(place)}</span></div>
      <p class="cap">До нажатия склад не меняется.</p>`;
  } else {
    main = `<p>Остатка нет — режем из нового листа.</p>`;
  }
  $('#action').hidden = false;
  const open = $('#priceDetails')?.open;
  $('#action').innerHTML = `<div class="act-main">${main}<p class="cap" id="actMsg" role="status"></p></div>${priceBlock(f)}`;
  if (open) $('#priceDetails').open = true;

  const pick = async (rid, csv, btn) => {
    btn.disabled = true;
    $('#actMsg').textContent = 'Резервирую…';
    try {
      await api.reserve(st.focus, rid, csv, tgt.version);
      await reload();
      focusOn('#afterTitle');
      $('#after').scrollIntoView({ block: 'start' }); // шаг 1 (резерв) виден над ответом и напоминанием
    } catch (e) {
      btn.disabled = false;
      if (/устарело/.test(e.message)) {   // план сменился после расчёта — пересчитываем, резерв по старому не делаем
        $('#actMsg').textContent = 'Сравнение устарело — пересчитываю…';
        clearCompareCache();
        const x = st.cmp && st.cmp.retry;
        await ui.refreshOrder();
        if (x) ui.runCompare(x.part, x.A, x.B, x.seed);
        return;
      }
      $('#actMsg').textContent = `Не удалось зарезервировать: ${e.message}. Выберите другой остаток.`;
    }
  };
  const on = (id, fn) => { const b = $(id); if (b) b.onclick = () => fn(b); };
  on('#pickBtn', b => pick(tgt.rid, tgt.csv, b));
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
    : r ? `напомните о стекле «${esc(r.group)}».` : '';
  const rs = f.reservation, place = (f.candidates.find(x => x.id === rs.remnant) || {}).place || '';
  const head = `<div class="after-head"><span class="step-n" aria-hidden="true">1</span>
    <span>Остаток <b>${esc(rs.remnant)}</b> ${rs.status === 'used' ? 'списан' : 'зарезервирован'} под заказ ${esc(rs.order)}${place ? ` · ${esc(place)}` : ''}</span>
    ${rs.status === 'used' ? '' : '<button class="linkbtn" id="unBtn2">Снять резерв</button>'}</div>`;
  el.innerHTML = head + `<div class="after-step"><h2 id="afterTitle"><span class="step-n" aria-hidden="true">2</span>Ответ клиенту</h2><p class="answer">${esc(card.client_answer)}</p>
    <div class="btn-row"><button class="btn-2" id="copyBtn">Скопировать ответ</button><span class="cap" id="copyMsg" role="status"></span></div></div>
  <div class="after-step"><h2><span class="step-n" aria-hidden="true">3</span>Напоминание</h2>${c
    ? `<p>Напишите клиенту <b>${c.client}</b> (${esc(c.type)}, ведёт ${c.manager}): ${offer}</p>
    <p class="cap">Почему он: последняя заявка ${c.app} в группе «${esc(r.group)}», как и деталь ${f.part}; модель оценивает возврат в течение 60 дней в ${Math.round(c.score * 100)}${NBSP}% (обучена на: ${esc(r.model_source || 'открытый набор кейса')}). Главное: ${c.reasons.map(esc).join(', ')}.</p>`
    : '<p class="muted">В истории заявок нет клиентов этой группы товаров.</p>'}</div>`;
  const un2 = $('#unBtn2');
  if (un2) un2.onclick = async () => { un2.disabled = true; await api.unreserve(st.focus); await reload(); focusOn('#pickBtn'); };
  $('#copyBtn').onclick = async () => {
    try { await navigator.clipboard.writeText(card.client_answer); $('#copyMsg').textContent = 'Скопировано'; }
    catch { $('#copyMsg').textContent = 'Выделите текст и скопируйте вручную'; }
  };
}
