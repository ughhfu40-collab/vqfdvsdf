// Сценарий ТЗ на экране заказа: новая деталь → остаток с местом на складе или NEW → подтверждение;
// вопрос клиента → ответ по базе знаний. Все расчёты — на сервере.
import { $, NBSP, fmt, sz, esc } from './format.js';
import * as api from './api.js';
import { st, ui } from './state.js';
import { scheme } from './schemes.js';

let last = null; // последний результат подбора

function form() {
  return { material_id: $('#qpMat').value, 'длина_мм': $('#qpL').value, 'ширина_мм': $('#qpW').value, 'премиум': $('#qpPrem').checked ? '1' : '0' };
}

function renderResult(r) {
  const out = $('#qpOut');
  const price = r.quote.status === 'ok'
    ? `Предварительная цена клиенту: <b>${fmt(r.quote.price)}${NBSP}₸</b> (${esc(r.quote.formula)}).`
    : `Цену уточнит менеджер: ${esc(r.quote.note)}.`;
  const head = `${esc(r.material_name)}, ${sz(r.size)}${r.premium ? ', премиум' : ''}.`;
  if (r.best) {
    const b = r.best;
    out.innerHTML = `<div class="result">${scheme({ ...b, reserved: [] }, { focus: 'новая', id: 'qp' })}
      <div class="txt"><p><b>Остаток ${b.id}</b> — ${esc(b.place)}. ${head} ${b.shared ? `Встаёт рядом с ${b.shared} уже запланированн${b.shared === 1 ? 'ой деталью' : 'ыми деталями'}, план не меняется.` : 'Остаток свободен.'}</p>
      <p class="cap">${price} Стоимость замещённого материала для KSM: ${fmt(r.ksm_cost)}${NBSP}₸.</p>
      <button class="btn-2" id="qpOk">Подтвердить ${b.id} и создать заказ</button></div></div>`;
    $('#qpOk').onclick = () => confirm1({ remnant: b.id }, $('#qpOk'));
    return;
  }
  const d = r.displace[0];
  out.innerHTML = `<div class="result"><div class="txt"><p><b>NEW — режем из нового листа.</b> ${head} ${esc(r.reason)}</p>
    <p class="cap">${price} Стоимость нового стекла: ${fmt(r.ksm_cost)}${NBSP}₸.</p>
    <button class="btn-2" id="qpNew">Создать заказ с новым листом</button>
    ${d ? `<p class="cap">Можно взять ${d.id} (${esc(d.place)}), но тогда на новый лист уйдут ${d.lost.map(x => `${x.part} из ${x.order}`).join(', ')} — минус ${fmt(d.lost_tg)}${NBSP}₸ замещённого материала по плану.</p>
    <button class="linkbtn" id="qpDisp">Взять ${d.id} и вытеснить ${d.lost.map(x => x.part).join(', ')}</button>` : ''}</div></div>`;
  $('#qpNew').onclick = () => confirm1({}, $('#qpNew'));
  const dp = $('#qpDisp');
  if (dp) dp.onclick = () => {
    if (!window.confirm(`Взять ${d.id} под новую деталь? ${d.lost.map(x => x.part).join(', ')} уйдут на новый лист.`)) return;
    confirm1({ remnant: d.id, displace: 1 }, dp);
  };
}

async function confirm1(extra, btn) {
  btn.disabled = true;
  try {
    const r = await api.quickConfirm({ ...form(), ...extra });
    $('#qpOut').innerHTML = `<p class="ok-line" style="margin-block-start:var(--s3)">Создан заказ ${r.order}, деталь ${r.part}: ${r.remnant ? `остаток ${r.remnant} зарезервирован` : 'режем из нового листа'}. План проверен validate.py: ошибок ${r.plan_check.errors}, пропусков ${r.plan_check.missing}.</p>
      <button class="linkbtn" id="qpOpen">Открыть заказ ${r.order}</button>`;
    st.S = await api.getState();
    ui.refreshPlanState();
    $('#qpOpen').onclick = () => ui.openOrder(r.order);
    $('#qpOpen').focus();
  } catch (e) {
    btn.disabled = false;
    $('#qpOut').insertAdjacentHTML('beforeend', `<p class="cap">Не удалось: ${esc(e.message)}.</p>`);
  }
}

export function initTools() {
  $('#qpMat').innerHTML = st.S.materials.map(m => `<option value="${m}">${m}</option>`).join('');
  $('#qpForm').onsubmit = async ev => {
    ev.preventDefault();
    $('#qpOut').innerHTML = '<p class="cap" style="margin-block-start:var(--s2)">Ищу остаток…</p>';
    try { last = await api.quickFind(form()); renderResult(last); }
    catch (e) { $('#qpOut').innerHTML = `<p class="cap" style="margin-block-start:var(--s2)">Проверьте поля: ${esc(e.message)}.</p>`; }
  };
  $('#askForm').onsubmit = async ev => {
    ev.preventDefault();
    try {
      const r = await api.ask($('#askQ').value, st.card?.order, st.focus);
      $('#askOut').innerHTML = `<p class="answer">${esc(r.answer)}</p>` + (r.queued
        ? `<p class="msg" data-kind="ok">Передано менеджеру — вопрос №${r.queued.id} в разделе «Вопросы».</p>`
        : '<p class="cap">Ответ только по активной базе знаний KSM. Цену, наличие, срок и скидку без менеджера ассистент не обещает.</p>');
      ui.refreshQueue?.();
    } catch (e) { $('#askOut').innerHTML = `<p class="cap">${esc(e.message)}.</p>`; }
  };
}
