// Каркас экрана: заказ и его детали, вкладки, запуск. Связывает модули через ui.*.
import { $, NBSP, fmt, fm2, pct, sz, esc, focusOn } from './format.js';
import * as api from './api.js';
import { st, ui, cur } from './state.js';
import { renderChoice, runCompare, clearCompareCache } from './schemes.js';
import { renderAction, renderAfter } from './actions.js';
import { initTools } from './tools.js';
import { initOrderPicker } from './order-picker.js';
import { renderHome, resetHome } from './home.js';
import { clearLife } from './life.js';
import { loadData, initData, loadQueue, refreshQueueCount, msg } from './data.js';

const qs = new URLSearchParams(location.search);
let orderRequest = 0;
const LIMIT = qs.get('limit'); // проверка состояния «сравнить не удалось»: ?limit=0.0001 (секунды на план)

Object.assign(ui, {
  // Свежая карточка заказа (резерв, версия плана) без запуска сравнения
  async refreshOrder() {
    if (!st.card) return;
    const order = st.card.order, part = st.focus;
    st.S = await api.getState();
    const card = await api.getOrder(order, part);
    if (st.card && st.card.order === order) { st.card = card; renderOrder(); }
  },
  refreshQueue: refreshQueueCount,
  openOrder, renderOrder, renderChoice, renderAction, renderAfter,
  runCompare: (part, A, B, seed) => runCompare(part, A, B, seed, LIMIT),
  refreshPlanState() {
    const c = st.S.plan_check;
    $('#planState').textContent = `Раскрой проверен validate.py: ${pct(c.coverage)} площади со склада, ошибок ${c.errors}, пропусков ${c.missing}`;
  },
});

const TABS = ['home', 'order', 'queue', 'managers', 'stock'];
// ?life=1 — сразу раскрыть «Вторую жизнь остатка» у детали из ссылки
st.lifeOpen = qs.get('life') === '1';
st.lifeScroll = st.lifeOpen;

async function init() {
  st.S = await api.getState();
  ui.refreshPlanState();
  $('#nmat').innerHTML = st.S.materials.map(m => `<option>${m}</option>`).join('');
  initTools();
  refreshQueueCount();
  resetHome();
  clearLife();
  // Прямые ссылки ?order=…&part=… открывают деталь сразу; без параметров — главная.
  // После загрузки файлов или сброса остаёмся в открытом разделе.
  const open = st.inited && TABS.find(x => !$('#t-' + x).hidden);
  const view = open || (qs.get('order') || qs.get('part') ? 'order' : TABS.includes(qs.get('view')) ? qs.get('view') : 'home');
  st.inited = true;
  st.card = open ? null : st.card;
  showTab(view);
  if (view === 'order') await openDefault();
}

async function openDefault() {
  const ids = new Set(st.S.orders.map(x => x.id)), demo = st.S.demo;
  let saved = null;
  try { saved = localStorage.getItem('ksm.order'); } catch {}
  const o = [qs.get('order'), saved, demo && demo.order, st.S.first_order].find(x => x && ids.has(x));
  if (!o) { renderEmpty(); return; }
  const p = qs.get('part') || (demo && o === demo.order ? demo.part : null);
  await openOrder(o, p);
}

function renderEmpty() {
  $('#orderTitle').textContent = 'Заказов нет';
  $('#orderMeta').textContent = 'Загрузите файл заказов, чтобы подобрать остатки.';
  st.card = null;
  $('#partPicker').hidden = true;
  $('#parts').innerHTML = '';
  $('#choice').innerHTML = `<h2 id="choiceTitle">Цена выбора</h2><p class="why">Список заказов пуст. Откройте раздел «Склад» и загрузите orders.csv — или добавьте деталь вручную ниже.</p>`;
  $('#plan').innerHTML = '';
  $('#workspace').classList.add('no-plan');
  $('#action').innerHTML = '';
  $('#action').hidden = true;
  $('#after').hidden = true;
}

async function openOrder(id, part) {
  const request = ++orderRequest;
  st.card = null;
  $('#partPicker').hidden = true;
  $('#after').hidden = true;
  $('#action').hidden = true;
  $('#orderTitle').textContent = 'Заказ ' + id;
  $('#orderMeta').textContent = '';
  $('#choice').setAttribute('aria-busy', 'true');
  $('#choice').innerHTML = '<h2 id="choiceTitle">Загружаю заказ…</h2>';
  $('#plan').innerHTML = '';
  let card;
  try { card = await api.getOrder(id, part); }
  catch (error) {
    if (request === orderRequest) {
      $('#choice').setAttribute('aria-busy', 'false');
      $('#choice').innerHTML = '<h2 id="choiceTitle">Не удалось открыть заказ</h2><p role="alert">' + esc(error.message) + '</p>';
    }
    return;
  }
  if (request !== orderRequest) return;
  st.card = card;
  try { localStorage.setItem('ksm.order', id); } catch {}
  if (!$('#t-order').hidden) history.replaceState(null, '', `/?order=${encodeURIComponent(id)}&part=${encodeURIComponent(card.focus)}${st.lifeOpen ? '&life=1' : ''}`);
  st.focus = st.card.focus;
  st.cmp = null;
  renderOrder();
  const f = cur(), c = f.candidates.map(x => x.id), demo = st.S.demo;
  if (c.length >= 2) {
    const isDemo = !!demo && f.part === demo.part;
    const qa = qs.get('A'), qb = qs.get('B'), fromUrl = qa && qb && qa !== qb && c.includes(qa) && c.includes(qb) && qs.get('part') === f.part;
    const A = fromUrl ? qa : isDemo && c.includes(demo.A) ? demo.A : c.includes(f.baseline?.id) ? f.baseline.id : c[0];
    const B = fromUrl ? qb : isDemo && c.includes(demo.B) && demo.B !== A ? demo.B : c.find(x => x !== A);
    ui.runCompare(f.part, A, B, isDemo ? demo.seed : 1);   // не ждём: заказ уже на экране по текущему плану
  } else {
    st.view = c.length ? 'one' : 'none';
    renderChoice(); renderAction();
  }
  if (request === orderRequest) renderAfter();
}

function renderOrder() {
  const f = cur(), { card } = st;
  $('#orderTitle').innerHTML = `<span class="o-num">Заказ ${esc(card.order)}</span> <span class="o-part">${esc(f.part)}</span>`;
  $('#orderMeta').innerHTML = `<b>${esc(f.material_name)}</b><span class="o-size">${sz(f.size)}</span><span>${esc(f.type)}${f.premium ? ' · премиум' : ''}</span>${f.tempered ? '<span>калёное: подходит только остаток того же размера ±2 мм</span>' : ''}`;
  document.title = `Заказ ${card.order} — KSM`;
  $('#partPicker').hidden = card.parts.length < 2;
  $('#partPickerTitle').textContent = `Все детали заказа (${card.parts.length})`;
  $('#parts').innerHTML = card.parts.map(p =>
    `<button aria-pressed="${p.part === st.focus}" data-p="${esc(p.part)}" title="${esc(p.material_name)}, ${p.size[0]}×${p.size[1]} мм">${esc(p.part)}` +
    `<span>${p.baseline ? esc(p.baseline.id) : 'новый лист'}</span><span class="sr">${esc(p.material_name)}, ${p.size[0]}×${p.size[1]} мм</span></button>`).join('');
  $('#parts').querySelectorAll('button').forEach(b => (b.onclick = () => openOrder(card.order, b.dataset.p)));
  const on = $('#parts [aria-pressed="true"]');  // на телефоне строка деталей прокручивается: показать выбранную
  if (on) $('#parts').scrollLeft = Math.max(0, on.offsetLeft - $('#parts').offsetLeft - 8);
}

/* ---------- вкладки ---------- */
function showTab(t) {
  document.querySelectorAll('.top nav button').forEach(x => (x.dataset.t === t ? x.setAttribute('aria-current', 'page') : x.removeAttribute('aria-current')));
  TABS.forEach(x => ($('#t-' + x).hidden = x !== t));
  if (t === 'home') { renderHome(); document.title = 'KSM — остатки стекла'; }
  else if (t === 'order' && st.card) document.title = `Заказ ${st.card.order} — KSM`;
  else if (t !== 'order') document.title = ({ managers: 'Менеджеры', stock: 'Склад и данные', queue: 'Вопросы' })[t] + ' — KSM';
  if (t === 'managers') loadManagers();
  if (t === 'stock') { loadStock(); loadData(); }
  if (t === 'queue') loadQueue();
}

document.querySelectorAll('.top nav button').forEach(b => (b.onclick = () => {
  const t = b.dataset.t;
  showTab(t);
  if (t === 'order') {
    if (st.card) history.replaceState(null, '', `/?order=${encodeURIComponent(st.card.order)}&part=${encodeURIComponent(st.focus)}`);
    else openDefault();
  } else history.replaceState(null, '', t === 'home' ? '/' : `/?view=${t}`);
  focusSection(t);
}));

// После смены раздела фокус — на заголовок раздела, а не на <main>: иначе браузер обводит рамкой весь экран.
function focusSection(t) {
  const h = $('#t-' + t).querySelector('h1,h2');
  if (h) focusOn('#' + (h.id || (h.id = 'h-' + t)));
}
$('#skipLink').onclick = ev => {
  ev.preventDefault();
  const t = TABS.find(x => !$('#t-' + x).hidden) || 'home';
  focusSection(t);
};

async function loadManagers() {
  const [m, d] = [await api.managers(), await api.data()], p = x => pct(x, 1);
  const apps = d.kinds.find(k => k.kind === 'applications');
  $('#mgrSub').textContent = `Показатели M1–M5 по файлу заявок: ${apps.source}, ${apps.rows} заявок, загружен ${apps.at}.`;
  const noLabel = m.some(r => r.доля_вернувшихся_60д == null);
  $('#mgrNote').hidden = !noLabel;
  $('#mgrNote').textContent = noLabel
    ? '«Нет данных» в колонке «Вернувшиеся за 60 дней»: в загруженном файле заявок нет колонки «вернулся_за_60_дней» (или она заполнена не во всех строках). '
      + 'Так устроен рабочий файл без метки: долю вернувшихся по нему посчитать нельзя — организаторы разрешили «нет данных». Остальные показатели посчитаны по этому файлу.'
    : '';
  $('#mgr').innerHTML = `<table><thead><tr><th scope="col">Менеджер</th><th scope="col">Заявок</th><th scope="col">Время ответа, мин</th><th scope="col">Конверсия</th><th scope="col">Вернувшиеся за 60 дней</th><th scope="col">Повторные</th><th scope="col">Средний чек (продажи)</th><th scope="col">Средняя сумма заявки</th><th scope="col">Жалобы</th><th scope="col">Скидки</th></tr></thead><tbody>${m.map(r =>
    `<tr><th scope="row">${r.manager}</th><td>${r.заявок}</td><td>${fm2(r.среднее_время_ответа_мин, 1)}</td><td>${p(r.конверсия)}</td><td>${r.доля_вернувшихся_60д != null ? p(r.доля_вернувшихся_60д) : '<span class="muted">нет данных</span>'}</td><td>${p(r.доля_повторных)}</td><td>${fmt(r.средний_чек_продажи)}${NBSP}₸</td><td>${fmt(r.средняя_сумма_заявки)}${NBSP}₸</td><td>${p(r.доля_жалоб)}</td><td>${p(r.доля_со_скидкой)}</td></tr>`).join('')}</tbody></table>`;
}

async function loadStock() {
  const c = await api.saleCards();
  $('#cards').innerHTML = `<table><thead><tr><th scope="col">Остаток</th><th scope="col">Что</th><th scope="col">Цена</th><th scope="col">Описание</th></tr></thead><tbody>${c.map(x =>
    `<tr><th scope="row">${x.remnant_id}</th><td>${esc(x.title.replace('Остаток: ', ''))}</td><td>${fmt(x.price_tg)}${NBSP}₸</td><td>${esc(x.description)}${x.top3_buyers ? '' : '<br><span class="cap">Покупатели не указаны: добавьте buyers_top50.csv в корень проекта.</span>'}</td></tr>`).join('')}</tbody></table>`;
}

$('#addBtn').onclick = async () => {
  msg('#addMsg', 'Добавляю и пересчитываю раскрой…', 'busy');
  try {
    const r = await api.addRemnant({ material_id: $('#nmat').value, 'длина_мм': $('#nl').value, 'ширина_мм': $('#nw').value, 'место': $('#npl').value, 'дефект': $('#nd').checked ? '1' : '0' });
    msg('#addMsg', `Остаток ${r.remnant_id} добавлен, раскрой пересчитан.`, 'ok');
    st.S = await api.getState(); ui.refreshPlanState(); loadStock();
  } catch (e) { msg('#addMsg', `Не удалось добавить: ${e.message}`, 'err'); }
};
initData(async () => { resetHome(); clearLife(); clearCompareCache(); st.card = null; await init(); });

let rt;
addEventListener('resize', () => {
  clearTimeout(rt);
  rt = setTimeout(() => { if (st.card && $('#choice').getAttribute('aria-busy') === 'false' && !$('#t-order').hidden) renderChoice(); }, 150);
});

$('#homeSearch').onclick = () => $('#orderSearch').click();  // второе действие главной — обычный поиск

initOrderPicker(order => {
  if ($('#t-order').hidden) showTab('order');
  const demo = st.S.demo;
  openOrder(order, demo?.order === order ? demo.part : null);
});

init().catch(e => {
  $('#choice').innerHTML = `<p>Не удалось загрузить данные: ${esc(e.message)}. Проверьте, что сервер запущен командой из README.</p>`;
});
