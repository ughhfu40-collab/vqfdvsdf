// «Данные» (загрузка файлов кейса, резервные копии, демоданные) и «Вопросы для менеджера» (очередь).
// Проверка и замена файлов — на сервере (app.py, Store.upload_files); здесь только интерфейс.
import { $, esc } from './format.js';
import * as api from './api.js';

export function msg(sel, text, kind) {
  const el = $(sel);
  el.textContent = text;
  el.dataset.kind = kind || '';
}

export async function loadData() {
  const d = await api.data();
  $('#stateDir').textContent = d.state_dir;
  $('#dataTable').innerHTML = `<table><thead><tr><th scope="col">Что</th><th scope="col">Сейчас загружено</th><th scope="col">Строк</th><th scope="col">Пример из пакета кейса</th></tr></thead><tbody>${d.kinds.map(k => k.batch
    ? `<tr><th scope="row">${esc(k.title)}<span class="cap"> · пакетная обработка</span></th><td>${k.result ? `<a href="${k.result}">Скачать ${esc(k.file)}</a>` : '<span class="muted">загрузите файл — получите ' + esc(k.file) + '</span>'}</td><td>—</td><td><a href="${k.example}">${esc(k.demo)}</a></td></tr>`
    : `<tr><th scope="row">${esc(k.title)}</th><td>${esc(k.source)}${k.at ? `<span class="cap"> · ${esc(k.at)}</span>` : ''}${k.kind === 'applications' ? `<br><span class="cap">Прогноз возврата: модель обучена на: ${esc(d.model_source)}</span>` : ''}${k.kind === 'kb' ? `<br><span class="cap">${esc(d.kb_source)}</span>` : ''}</td><td class="num">${k.rows}</td><td><a href="${k.example}">${esc(k.demo)}</a></td></tr>`).join('')}</tbody></table>`;
  $('#backupList').innerHTML = d.backups.length
    ? `<p class="cap">Последние копии (папка backups): ${d.backups.map(b => `<b>${esc(b.id)}</b> — ${esc(b.why)}`).join('; ')}.</p>`
    : '<p class="cap">Резервных копий пока нет: они появляются при каждой загрузке файлов.</p>';
  return d;
}

function readAll(files) {
  return Promise.all([...files].map(f => f.text().then(content => ({ name: f.name, content }))));
}

export function initData(onChanged) {
  $('#upBtn').onclick = async () => {
    const files = $('#upFiles').files;
    if (!files.length) { msg('#upMsg', 'Выберите один или несколько файлов.', 'err'); return; }
    msg('#upMsg', 'Проверяю файлы и пересчитываю раскрой…', 'busy');
    $('#upResult').innerHTML = '';
    $('#upBtn').disabled = true;
    try {
      const r = await api.uploadFiles(await readAll(files));
      const parts = r.files.map(f => `${f.title} — ${f.name} (${f.rows})`);
      const batch = Object.values(r.batch || {});
      msg('#upMsg', (parts.length ? `Загружено: ${parts.join('; ')}.` : 'Файлы обработаны.') +
        (r.plan_check ? ` Раскрой пересчитан и проверен validate.py: ошибок ${r.plan_check.errors}.` : '') +
        (r.archived.length ? ` Списанные позиции, которых нет в новых файлах, перенесены в историю списаний: ${r.archived.join(', ')}.` : ''), 'ok');
      $('#upResult').innerHTML = batch.map(b => `<p class="batch-line"><a class="btn-2" href="/api/batch/${b.file}" download>Скачать ${b.file}</a>
        <span>${esc(b.name)}: ${b.rows} строк${b.to_manager != null ? `, ${b.to_manager} — «уточню у менеджера»` : ''}${b.errors != null ? `, ошибок в ценах: ${b.errors}` : ''}${b.manual && b.manual.length ? `; проверить вручную (неверная единица, цены в базе нет): ${b.manual.map(esc).join(', ')}` : ''}.</span></p>`).join('');
      $('#upFiles').value = '';
      if (parts.length) await onChanged();
      await loadData();
    } catch (e) { msg('#upMsg', e.message, 'err'); }
    finally { $('#upBtn').disabled = false; }
  };
  $('#restoreBtn').onclick = async () => {
    if (!confirm('Вернуть рабочие файлы из последней резервной копии? Текущие файлы тоже сохранятся в копию.')) return;
    msg('#upMsg', 'Восстанавливаю…', 'busy');
    try { const b = await api.restore(); msg('#upMsg', `Восстановлена копия ${b.id} (${b.why}).`, 'ok'); await onChanged(); await loadData(); }
    catch (e) { msg('#upMsg', `Не удалось: ${e.message}`, 'err'); }
  };
  $('#resetBtn').onclick = async () => {
    if (!confirm('Заменить ВСЕ рабочие данные демоданными кейса?\n\nСклад, заказы, материалы, база знаний и заявки станут учебными, все резервы будут сняты. '
      + 'Текущие файлы сохранятся в резервную копию — их можно вернуть кнопкой «Вернуть последнюю резервную копию». Очередь вопросов не изменится.')) return;
    msg('#upMsg', 'Загружаю демоданные…', 'busy');
    try { await api.reset(); msg('#upMsg', 'Загружены демоданные кейса. Прежние файлы — в резервной копии.', 'ok'); await onChanged(); await loadData(); }
    catch (e) { msg('#upMsg', `Не удалось: ${e.message}`, 'err'); }
  };
}

// ---------- очередь «Требует ответа»
export async function refreshQueueCount() {
  try {
    const q = await api.queue();
    const n = q.filter(x => x.status === 'open').length;
    $('#qCount').hidden = !n;
    $('#qCount').textContent = n;
    return q;
  } catch { return []; }
}

export async function loadQueue() {
  $('#queueList').innerHTML = '<p class="block pending-line" role="status"><span class="spin" aria-hidden="true"></span>Загружаю вопросы…</p>';
  const q = await refreshQueueCount();
  const open = q.filter(x => x.status === 'open').reverse(), done = q.filter(x => x.status === 'done').reverse();
  const item = x => `<li class="q-item${x.status === 'done' ? ' is-done' : ''}">
    <div class="q-head"><span class="cap">${esc(x.at)}${x.order ? ` · заказ <a href="/?order=${encodeURIComponent(x.order)}${x.part ? '&part=' + encodeURIComponent(x.part) : ''}">${esc(x.order)}</a>` : ''}</span>
      ${x.status === 'open' ? `<button class="btn-2" data-done="${x.id}">Отметить обработанным</button>` : `<span class="cap">обработан ${esc(x.done_at || '')}</span>`}</div>
    <p class="q-text">${esc(x.question)}</p>
    <p class="cap">Ассистент ответил клиенту: ${esc(x.answer)}</p></li>`;
  $('#queueList').innerHTML = (open.length
    ? `<ul class="q-list">${open.map(item).join('')}</ul>`
    : '<div class="block empty-state"><b>Нет вопросов, требующих ответа</b><p class="cap">Сюда попадают вопросы из поля «Вопрос клиента» в заказе, на которые в базе знаний нет ответа.</p></div>') +
    (done.length ? `<details class="more"><summary>Обработанные (${done.length})</summary><ul class="q-list">${done.map(item).join('')}</ul></details>` : '');
  $('#queueList').querySelectorAll('[data-done]').forEach(b => (b.onclick = async () => {
    b.disabled = true;
    try { await api.queueDone(+b.dataset.done); await loadQueue(); }
    catch (e) { b.disabled = false; b.textContent = 'Не удалось — ещё раз'; }
  }));
}
